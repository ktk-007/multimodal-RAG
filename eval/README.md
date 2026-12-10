# Evaluation suite

Measures how well the app finds evidence and how often it hallucinates, on free public benchmarks,
using only free local models. Results and analysis: [RESULTS.md](RESULTS.md).

| Step | Command | Needs |
|---|---|---|
| 1. Build the question set | `python eval/build_dataset.py` | internet (Hugging Face) |
| 2. Retrieval only | `python eval/run_eval.py --retrieval-only` | CPU |
| 3. Full run (answers) | `python eval/run_eval.py --name baseline` | Ollama + `gemma4:e2b` (or any LLM the app supports) |
| 4. Grade answers | `python eval/judge.py --name baseline` | Ollama + `qwen3:4b` (judge) |
| 5. Faithfulness (optional) | `python eval/faithfulness.py --name baseline` | `torch`, `transformers` (CPU is fine) |
| 6. Report | `python eval/report.py baseline strict` | — |

Run everything from the repo root with the backend's virtualenv (`pip install -r eval/requirements.txt` adds pandas).
The app is used in-process against `eval/.work/` so your own knowledge base is never touched. Every run is resumable.
Try a hallucination guard by setting the same env vars the app reads, e.g.
`STRICT_GROUNDING=true MIN_ANSWER_RERANK=-6 python eval/run_eval.py --name strict_gate`.

## Data

- **MMLongBench-Doc** (Ma et al., NeurIPS 2024 Datasets & Benchmarks): 3 documents per document type (7 types, seed 42)
  → 21 real PDFs (research reports, papers, 10-K filings, brochures, manuals, slide decks), every question of those
  documents: 167 questions, 36 labeled "Not answerable". Evidence is labeled by page and by type (text, layout, table, chart, figure).
- **SQuAD 2.0 dev** (Rajpurkar et al., 2018): 8 Wikipedia articles (seed 42), 8 answerable + 5 unanswerable questions each
  → 104 questions, 40 unanswerable. Unanswerable questions were written by crowd workers to look answerable from the article.

## Metrics

- **Retrieval** (answerable questions): Recall@k / Hit@k / MRR / nDCG@10 over the reranked candidate list. The ranking unit
  is a page for PDFs (the benchmark labels pages) and a chunk for SQuAD (a chunk is relevant if it contains the gold answer
  from the gold paragraph). **Context hit** = at least one gold item is in what the LLM actually sees;
  **context precision** = share of those items that are gold.
- **Answers** (LLM judge, `qwen3:4b`, temperature 0): correct / partial / incorrect / abstained against the gold answer.
  *Accuracy* = correct on answerable questions. *Hallucination on unanswerable* = it answered instead of declining.
  *False refusal* = declined although the answer was available.
- **Groundedness**: the judge checks every claim of an answer against the retrieved sources (text and captions only).
  **HHEM**: Vectara's open hallucination classifier as a second, non-LLM opinion.
- **Citations**: share of answers that cite; *citation precision* = cited sources that are gold evidence; citation numbers
  that don't exist.
