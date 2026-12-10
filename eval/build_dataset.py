"""Build the labeled evaluation set from two free public benchmarks.

1. MMLongBench-Doc (NeurIPS 2024 D&B) - long, real-world multimodal PDFs (reports, papers,
   brochures, manuals, 10-Ks, slide decks). Every question is labeled with evidence pages and
   evidence type (text / layout / table / chart / figure); ~22% are labeled "Not answerable".
2. SQuAD 2.0 (dev split) - Wikipedia articles with answerable questions plus adversarial
   *unanswerable* questions written to look answerable. A direct hallucination probe.

The sample is stratified and seeded, so anyone re-running this gets the same questions.
PDFs are downloaded at build time (not committed; they belong to their publishers).

Usage:  python eval/build_dataset.py [--mm-docs-per-type 3] [--squad-articles 8]
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import random
import urllib.request
from pathlib import Path

HF = "https://huggingface.co/datasets"
MMLB = f"{HF}/yubo2333/MMLongBench-Doc/resolve/main"
SQUAD = f"{HF}/rajpurkar/squad_v2/resolve/main/squad_v2/validation-00000-of-00001.parquet"
ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "rag-eval/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def build_mmlb(per_type: int, seed: int) -> list[dict]:
    import pandas as pd

    df = pd.read_parquet(io.BytesIO(fetch(f"{MMLB}/data/train-00000-of-00001.parquet")))
    rng = random.Random(seed)
    docs: list[str] = []
    for dtype in sorted(df.doc_type.unique()):
        ids = sorted(df[df.doc_type == dtype].doc_id.unique())
        docs += rng.sample(ids, min(per_type, len(ids)))
    out_dir = DATA / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for doc in docs:
        pdf = out_dir / doc
        if not pdf.exists():
            print("downloading", doc)
            pdf.write_bytes(fetch(f"{MMLB}/documents/{urllib.request.quote(doc)}"))
        for i, r in df[df.doc_id == doc].iterrows():
            unans = str(r.answer).strip() == "Not answerable"
            rows.append({
                "id": f"mmlb-{i}",
                "dataset": "mmlongbench",
                "collection": "eval-mmlb",
                "doc": doc,
                "doc_type": r.doc_type,
                "question": r.question,
                "answers": [] if unans else [str(r.answer)],
                "answerable": not unans,
                "answer_format": r.answer_format,
                "evidence_pages": [int(p) for p in ast.literal_eval(r.evidence_pages or "[]")],
                "evidence_sources": list(ast.literal_eval(r.evidence_sources or "[]")),
            })
    return rows


def build_squad(n_articles: int, per_article_ans: int, per_article_unans: int, seed: int) -> list[dict]:
    import pandas as pd

    df = pd.read_parquet(io.BytesIO(fetch(SQUAD)))
    rng = random.Random(seed)
    titles = rng.sample(sorted(df.title.unique()), n_articles)
    out_dir = DATA / "docs"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for t in titles:
        sub = df[df.title == t]
        paras = list(dict.fromkeys(sub.context))
        name = f"squad_{t}.md"
        (out_dir / name).write_text(f"# {t.replace('_', ' ')}\n\n" + "\n\n".join(paras), "utf-8")
        ans = [r for _, r in sub.iterrows() if len(r.answers["text"])]
        una = [r for _, r in sub.iterrows() if not len(r.answers["text"])]
        for r in rng.sample(ans, min(per_article_ans, len(ans))) + rng.sample(una, min(per_article_unans, len(una))):
            answerable = bool(len(r.answers["text"]))
            rows.append({
                "id": f"squad-{r.id}",
                "dataset": "squad2",
                "collection": "eval-squad",
                "doc": name,
                "doc_type": "Wikipedia",
                "question": r.question,
                "answers": sorted(set(r.answers["text"])),
                "answerable": answerable,
                "answer_format": "Str",
                "gold_context": r.context,
                "evidence_pages": [],
                "evidence_sources": ["Pure-text (Plain-text)"] if answerable else [],
            })
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mm-docs-per-type", type=int, default=3)
    ap.add_argument("--squad-articles", type=int, default=8)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()
    rows = build_mmlb(a.mm_docs_per_type, a.seed) + build_squad(a.squad_articles, 8, 5, a.seed)
    DATA.mkdir(exist_ok=True)
    with open(DATA / "questions.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    n_mm = sum(r["dataset"] == "mmlongbench" for r in rows)
    print(f"{len(rows)} questions ({n_mm} MMLongBench-Doc, {len(rows) - n_mm} SQuAD 2.0), "
          f"{sum(not r['answerable'] for r in rows)} unanswerable -> {DATA / 'questions.jsonl'}")


if __name__ == "__main__":
    main()
