"""Run the RAG app's real pipeline (ingest -> hybrid retrieval -> LLM answer) over the eval set.

Everything runs in-process against a separate data dir (eval/.work/), so your own knowledge
base is never touched. Uses the same settings/env vars as the app (LLM_PROVIDER, LLM_MODEL, ...).

  python eval/run_eval.py --retrieval-only            # no LLM needed
  python eval/run_eval.py --name baseline             # full run, writes eval/results/baseline.jsonl
  STRICT_GROUNDING=true MIN_ANSWER_RERANK=-6 python eval/run_eval.py --name strict_gate
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("DATA_DIR", str(ROOT / ".work" / "data"))
os.environ.setdefault("CAPTION_IMAGES", "false")
os.environ.setdefault("EMBED_THREADS", "2")  # keep the machine responsive while the eval runs
sys.path.insert(0, str(ROOT.parent / "backend"))

from app.config import get_settings  # noqa: E402
from app.ingest.pipeline import Ingestor  # noqa: E402
from app.retrieval import retrieve  # noqa: E402
from app.store import get_store  # noqa: E402


def load_questions(path: Path, limit: int | None, datasets: set[str] | None) -> list[dict]:
    qs = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    if datasets:
        qs = [q for q in qs if q["dataset"] in datasets]
    return qs[:limit] if limit else qs


def ingest_all(qs: list[dict]) -> dict[tuple[str, str], str]:
    """Ingest every document the questions need (once). Returns (collection, filename) -> doc_id."""
    store = get_store()
    ing = Ingestor()
    need = sorted({(q["collection"], q["doc"]) for q in qs})
    out = {}
    for coll, name in need:
        existing = store.find_by_source(name, coll)
        if existing:
            out[(coll, name)] = existing["id"]
            continue
        path = ROOT / "data" / "docs" / name
        t = time.time()
        job = ing._new_job(name, coll)
        ing._run(job, lambda j, did, p=path, n=name: ing._parse_file(j, p, n, did))
        if job.status != "done":
            raise SystemExit(f"Ingestion failed for {name}: {job.error}")
        print(f"ingested {name}: {job.message} in {time.time() - t:.0f}s", flush=True)
        out[(coll, name)] = job.doc_id
    return out


def relevant(q: dict, row: dict) -> bool:
    """Is a retrieved item gold evidence for q?"""
    if q["dataset"] == "mmlongbench":
        return bool(row.get("page")) and int(row["page"]) in q["evidence_pages"]
    text = row.get("text", "")
    # SQuAD: the chunk must contain the gold answer AND come from the gold paragraph
    ctx = q.get("gold_context", "")
    probe = ctx[:80]
    return any(a in text for a in q["answers"]) and (probe in text or ctx[-80:] in text)


def unit(q: dict, row: dict) -> str:
    """Ranking unit: a page for PDFs (benchmark labels are page-level), a chunk for text."""
    return f"p{row.get('page')}" if q["dataset"] == "mmlongbench" else row["id"]


def retrieval_record(q: dict, ranked: list, sources: list[dict]) -> dict:
    seen, units = set(), []
    for row, rr, vs in ranked:
        u = unit(q, row)
        if u in seen:
            continue
        seen.add(u)
        units.append({"unit": u, "rel": relevant(q, row), "rerank": rr, "kind": row["kind"], "page": row.get("page")})
    ctx = [{"n": s["n"], "kind": s["kind"], "page": s["page"], "score": s["score"],
            "rel": relevant(q, {"page": s["page"], "text": s["text"], "id": s["id"]})} for s in sources]
    n_gold = len(set(q["evidence_pages"])) if q["dataset"] == "mmlongbench" else 1
    return {"ranked_units": units[:20], "n_gold": n_gold, "context": ctx,
            "top_rerank": max((s["score"] for s in sources), default=None)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(ROOT / "data" / "questions.jsonl"))
    ap.add_argument("--name", default="baseline")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--datasets", help="comma list: mmlongbench,squad2")
    a = ap.parse_args()

    qs = load_questions(Path(a.questions), a.limit, set(a.datasets.split(",")) if a.datasets else None)
    s = get_settings()
    print(f"{len(qs)} questions | LLM {s.llm_provider}:{s.llm_model} | data {s.data_dir}", flush=True)
    doc_ids = ingest_all(qs)

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"{a.name}{'_retrieval' if a.retrieval_only else ''}.jsonl"
    done = set()
    if out_path.exists():  # resume
        done = {json.loads(line)["id"] for line in out_path.read_text("utf-8").splitlines() if line.strip()}
    f = open(out_path, "a", encoding="utf-8")
    config = {k: getattr(s, k) for k in ("llm_provider", "llm_model", "llm_temperature", "text_embed_model",
                                         "reranker_model", "top_k_text", "top_k_images", "top_k_tables",
                                         "strict_grounding", "min_answer_rerank")}

    from app.rag import answer_stream

    for i, q in enumerate(qs, 1):
        if q["id"] in done:
            continue
        did = doc_ids[(q["collection"], q["doc"])]
        scope = [did] if q["dataset"] == "mmlongbench" else None  # MMLongBench is a per-document benchmark
        rec = {k: q[k] for k in ("id", "dataset", "doc", "doc_type", "question", "answers", "answerable",
                                 "evidence_pages", "evidence_sources", "answer_format")}
        rec["config"] = config
        t0 = time.time()
        trace: dict = {}
        sources = retrieve(q["question"], q["collection"], scope, trace=trace)
        rec["retrieval_s"] = round(time.time() - t0, 3)
        rec.update(retrieval_record(q, trace.get("ranked", []), sources))
        if not a.retrieval_only:
            t0 = time.time()
            text, cited, err, gated = [], [], None, False
            for ev in answer_stream(q["question"], q["collection"], None, scope):
                if ev["type"] == "sources":
                    srcs = ev["sources"]
                    rec["context_text"] = [
                        {"n": x["n"], "kind": x["kind"], "page": x["page"], "text": x["text"][:3000]} for x in srcs]
                elif ev["type"] == "token":
                    text.append(ev["text"])
                elif ev["type"] == "done":
                    cited = ev.get("cited", [])
                    gated = bool(ev.get("gated"))
                elif ev["type"] == "error":
                    err = ev["message"]
            rec.update({"answer": "".join(text), "cited": cited, "gated": gated, "error": err,
                        "answer_s": round(time.time() - t0, 2)})
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        if i % 10 == 0 or i == len(qs):
            print(f"{i}/{len(qs)}", flush=True)
    f.close()
    print("wrote", out_path)


if __name__ == "__main__":
    main()
