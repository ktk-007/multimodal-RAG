"""Run the RAG app's real pipeline (ingest -> hybrid retrieval -> LLM answer) over the eval set.

Everything runs in-process against a separate data dir (eval/.work/), so your own knowledge
base is never touched. Uses the same settings/env vars as the app (LLM_PROVIDER, LLM_MODEL, ...).

  python eval/run_eval.py --retrieval-only            # no LLM needed
  python eval/run_eval.py --name baseline             # full run, writes eval/results/baseline.jsonl
  STRICT_GROUNDING=true MIN_ANSWER_RERANK=-6 python eval/run_eval.py --name strict_gate

Low-RAM machines: split the run so the embedding models and the LLM are never in memory together.
  python eval/run_eval.py --phase retrieve            # ingest + retrieve, saves results/_retrieved.jsonl
  python eval/run_eval.py --phase generate --name baseline   # LLM only (no embedding models loaded)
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


def load_questions(path: Path, limit: int | None, datasets: set[str] | None) -> list[dict]:
    qs = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    if datasets:
        qs = [q for q in qs if q["dataset"] in datasets]
    return qs[:limit] if limit else qs


def ingest_all(qs: list[dict]) -> dict[tuple[str, str], str]:
    """Ingest every document the questions need (once). Returns (collection, filename) -> doc_id."""
    from app.ingest.pipeline import Ingestor
    from app.store import get_store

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
    for row, rr, _vs in ranked:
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


QFIELDS = ("id", "dataset", "doc", "doc_type", "question", "answers", "answerable", "evidence_pages",
           "evidence_sources", "answer_format")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def config_dict() -> dict:
    s = get_settings()
    return {k: getattr(s, k) for k in ("llm_provider", "llm_model", "llm_temperature", "text_embed_model",
                                       "reranker_model", "top_k_text", "top_k_images", "top_k_tables",
                                       "strict_grounding", "min_answer_rerank")}


def do_retrieve(qs: list[dict], out_path: Path, keep_sources: bool) -> None:
    from app.retrieval import retrieve

    doc_ids = ingest_all(qs)
    done = {r["id"] for r in read_jsonl(out_path)}
    with open(out_path, "a", encoding="utf-8") as f:
        for i, q in enumerate(qs, 1):
            if q["id"] in done:
                continue
            did = doc_ids[(q["collection"], q["doc"])]
            scope = [did] if q["dataset"] == "mmlongbench" else None  # MMLongBench is a per-document benchmark
            rec = {k: q[k] for k in QFIELDS}
            t0 = time.time()
            trace: dict = {}
            sources = retrieve(q["question"], q["collection"], scope, trace=trace)
            rec["retrieval_s"] = round(time.time() - t0, 3)
            rec.update(retrieval_record(q, trace.get("ranked", []), sources))
            if keep_sources:
                rec["sources"] = sources
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if i % 10 == 0 or i == len(qs):
                print(f"retrieved {i}/{len(qs)}", flush=True)


def do_generate(retrieved: list[dict], out_path: Path) -> None:
    """LLM step only. Imports nothing that loads embedding models."""
    from app.rag import NOT_FOUND, build_messages, generate, is_gated

    done = {r["id"] for r in read_jsonl(out_path)}
    config = config_dict()
    with open(out_path, "a", encoding="utf-8") as f:
        for i, r in enumerate(retrieved, 1):
            if r["id"] in done:
                continue
            sources = r["sources"]
            rec = {k: v for k, v in r.items() if k != "sources"}
            rec["config"] = config
            rec["context_text"] = [{"n": x["n"], "kind": x["kind"], "page": x["page"], "text": x["text"][:3000]}
                                   for x in sources]
            t0 = time.time()
            text, cited, err, gated = [], [], None, False
            if is_gated(sources):
                text, gated = [NOT_FOUND], True
            elif not sources:
                text = ["I couldn't find anything relevant in this knowledge base yet."]
            else:
                messages, images = build_messages(r["question"], sources)
                for ev in generate(messages, images, sources):
                    if ev["type"] == "token":
                        text.append(ev["text"])
                    elif ev["type"] == "done":
                        cited = ev.get("cited", [])
                    elif ev["type"] == "error":
                        err = ev["message"]
            if err:  # don't record LLM outages as answers; a re-run resumes here
                raise SystemExit(f"LLM error on {r['id']}: {err}")
            rec.update({"answer": "".join(text), "cited": cited, "gated": gated, "error": err,
                        "answer_s": round(time.time() - t0, 2)})
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            if i % 10 == 0 or i == len(retrieved):
                print(f"answered {i}/{len(retrieved)}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(ROOT / "data" / "questions.jsonl"))
    ap.add_argument("--name", default="baseline")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--phase", choices=("all", "retrieve", "generate"), default="all")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--datasets", help="comma list: mmlongbench,squad2")
    a = ap.parse_args()

    qs = load_questions(Path(a.questions), a.limit, set(a.datasets.split(",")) if a.datasets else None)
    s = get_settings()
    print(f"{len(qs)} questions | LLM {s.llm_provider}:{s.llm_model} | data {s.data_dir}", flush=True)
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    if a.retrieval_only:
        do_retrieve(qs, out_dir / f"{a.name}_retrieval.jsonl", keep_sources=False)
        return
    staged = out_dir / "_retrieved.jsonl"  # retrieval is deterministic: shared by every LLM variant
    if a.phase in ("all", "retrieve"):
        do_retrieve(qs, staged, keep_sources=True)
    if a.phase in ("all", "generate"):
        ids = {q["id"] for q in qs}
        retrieved = [r for r in read_jsonl(staged) if r["id"] in ids]
        if len(retrieved) < len(qs):
            raise SystemExit(f"only {len(retrieved)}/{len(qs)} questions retrieved: run --phase retrieve first")
        do_generate(retrieved, out_dir / f"{a.name}.jsonl")
    print("done")


if __name__ == "__main__":
    main()
