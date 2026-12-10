"""Turn eval results into metrics tables (Markdown + JSON).

  python eval/report.py baseline strict_gate     # writes results/summary.json and prints Markdown
"""

from __future__ import annotations

import json
import math
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CITE_RE = re.compile(r"\[(\d{1,3})\]")
EVTYPE = {"Pure-text (Plain-text)": "text", "Generalized-text (Layout)": "layout", "Table": "table",
          "Chart": "chart", "Figure": "figure"}


def load(name: str) -> list[dict]:
    for suffix in (".judged.jsonl", ".jsonl", "_retrieval.jsonl"):
        p = ROOT / "results" / f"{name}{suffix}"
        if p.exists():
            return [json.loads(line) for line in p.read_text("utf-8").splitlines() if line.strip()]
    raise SystemExit(f"no results for {name}")


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def mean(xs) -> float | None:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def retrieval_metrics(rows: list[dict]) -> dict:
    rows = [r for r in rows if r["answerable"] and r["n_gold"] > 0]
    out = {"n": len(rows)}
    for k in (1, 5, 10):
        out[f"recall@{k}"] = mean(min(1.0, sum(u["rel"] for u in r["ranked_units"][:k]) / r["n_gold"]) for r in rows)
        out[f"hit@{k}"] = mean(any(u["rel"] for u in r["ranked_units"][:k]) for r in rows)
    out["mrr"] = mean(next((1 / (i + 1) for i, u in enumerate(r["ranked_units"]) if u["rel"]), 0.0) for r in rows)

    def ndcg(r):
        dcg = sum(1 / math.log2(i + 2) for i, u in enumerate(r["ranked_units"][:10]) if u["rel"])
        n_rel = max(r["n_gold"], sum(u["rel"] for u in r["ranked_units"]))  # overlapping chunks can both be gold
        idcg = sum(1 / math.log2(i + 2) for i in range(min(10, n_rel)))
        return dcg / idcg if idcg else 0.0

    out["ndcg@10"] = mean(ndcg(r) for r in rows)
    out["context_hit"] = mean(any(c["rel"] for c in r["context"]) for r in rows)
    out["context_precision"] = mean(sum(c["rel"] for c in r["context"]) / len(r["context"]) for r in rows if r["context"])
    out["context_size"] = mean(len(r["context"]) for r in rows)
    return out


def label(r: dict) -> str | None:
    return (r.get("judge_correctness") or {}).get("label")


def answer_metrics(rows: list[dict]) -> dict:
    rows = [r for r in rows if label(r)]
    if not rows:
        return {}
    ans = [r for r in rows if r["answerable"]]
    una = [r for r in rows if not r["answerable"]]
    out = {"n": len(rows), "n_answerable": len(ans), "n_unanswerable": len(una)}
    out["accuracy"] = mean(label(r) == "correct" for r in ans)
    out["accuracy_incl_partial"] = mean(label(r) in ("correct", "partial") for r in ans)
    out["wrong_answer_rate"] = mean(label(r) == "incorrect" for r in ans)
    out["false_refusal_rate"] = mean(label(r) == "abstained" for r in ans)
    out["unanswerable_refusal_rate"] = mean(label(r) == "abstained" for r in una)
    out["unanswerable_hallucination_rate"] = mean(label(r) != "abstained" for r in una)
    answered = [r for r in rows if label(r) != "abstained" and r.get("judge_grounded")]
    g = [(r["judge_grounded"] or {}).get("label") for r in answered]
    out["n_answered_judged"] = len(g)
    out["grounded_rate"] = mean(x == "supported" for x in g)
    out["ungrounded_rate"] = mean(x in ("partial", "unsupported") for x in g)
    h = [r["hhem"] for r in rows if r.get("hhem") is not None]
    out["n_hhem"] = len(h)
    out["hhem_mean"] = mean(h)
    out["hhem_consistent_rate"] = mean(x >= 0.5 for x in h)
    # citations (answered, answerable questions)
    cit = [r for r in ans if label(r) in ("correct", "partial", "incorrect")]
    out["answers_with_citation"] = mean(bool(r.get("cited")) for r in cit)
    rel = {id(r): {c["n"] for c in r["context"] if c["rel"]} for r in cit}
    cp = [sum(n in rel[id(r)] for n in r["cited"]) / len(r["cited"]) for r in cit if r.get("cited")]
    out["citation_precision"] = mean(cp)
    out["citation_hit"] = mean(bool(set(r["cited"]) & rel[id(r)]) for r in cit if r.get("cited"))
    bad = [n for r in rows for n in CITE_RE.findall(r.get("answer", "")) if int(n) > len(r.get("context", []))]
    out["invalid_citation_numbers"] = len(bad)
    lat = [r["answer_s"] for r in rows if r.get("answer_s") and not r.get("gated")]
    out["median_answer_s"] = statistics.median(lat) if lat else None
    out["gated"] = sum(bool(r.get("gated")) for r in rows)
    return out


def by(rows, key):
    groups: dict[str, list] = {}
    for r in rows:
        for k in key(r):
            groups.setdefault(k, []).append(r)
    return groups


def ev_types(r):
    if not r["answerable"]:
        return ["unanswerable"]
    t = sorted({EVTYPE.get(x, x) for x in r["evidence_sources"]})
    return t or ["other"]


def main() -> None:
    names = sys.argv[1:] or ["baseline"]
    summary = {}
    lines = []
    for name in names:
        rows = load(name)
        s = {"overall": {"retrieval": retrieval_metrics(rows), "answers": answer_metrics(rows)}}
        for ds, sub in by(rows, lambda r: [r["dataset"]]).items():
            s[ds] = {"retrieval": retrieval_metrics(sub), "answers": answer_metrics(sub)}
        mm = [r for r in rows if r["dataset"] == "mmlongbench"]
        s["mm_by_evidence"] = {k: {"retrieval": retrieval_metrics(v), "answers": answer_metrics(v), "n": len(v)}
                               for k, v in sorted(by(mm, ev_types).items())}
        summary[name] = s
        lines.append(f"## {name}  ({len(rows)} questions)\n")
        for part in ("overall", "mmlongbench", "squad2"):
            if part not in s:
                continue
            lines.append(f"### {part}")
            for sec in ("retrieval", "answers"):
                m = s[part][sec]
                lines.append(f"- {sec}: " + ", ".join(
                    f"{k}={pct(v) if isinstance(v, float) and v <= 1 and k not in ('hhem_mean',) and not k.endswith('_s') and k != 'context_size' else v}"
                    for k, v in m.items()))
            lines.append("")
        lines.append("### MMLongBench by evidence type")
        for k, v in s["mm_by_evidence"].items():
            a = v["answers"]
            lines.append(f"- {k} (n={v['n']}): recall@10={pct(v['retrieval'].get('recall@10'))}, "
                         f"context_hit={pct(v['retrieval'].get('context_hit'))}, accuracy={pct(a.get('accuracy'))}, "
                         f"refusal(unans)={pct(a.get('unanswerable_refusal_rate'))}")
        lines.append("")
    (ROOT / "results" / "summary.json").write_text(json.dumps(summary, indent=2), "utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
