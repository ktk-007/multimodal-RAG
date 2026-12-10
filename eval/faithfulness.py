"""Faithfulness score with Vectara HHEM-2.1-Open (free, open, runs on CPU).

HHEM is a T5-based classifier trained to detect hallucinations: given (sources, answer) it returns
P(answer is consistent with the sources). >= 0.5 is "consistent". Abstentions are skipped.

  pip install torch transformers --index-url https://download.pytorch.org/whl/cpu  (torch)
  python eval/faithfulness.py --name baseline     # adds "hhem" to results/baseline.judged.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CITE = re.compile(r"\s*\[\d{1,3}\]")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="baseline")
    a = ap.parse_args()
    from transformers import AutoModelForSequenceClassification

    model = AutoModelForSequenceClassification.from_pretrained(
        "vectara/hallucination_evaluation_model", trust_remote_code=True)
    model.eval()
    path = ROOT / "results" / f"{a.name}.judged.jsonl"
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]
    todo = [r for r in rows if r.get("context_text") and r.get("answer") and not r.get("gated")
            and (r.get("judge_correctness") or {}).get("label") != "abstained"]
    pairs = [("\n\n".join(s["text"] for s in r["context_text"]), CITE.sub("", r["answer"])) for r in todo]
    scores = []
    for i in range(0, len(pairs), 8):
        scores += [float(x) for x in model.predict(pairs[i:i + 8])]
    for r, sc in zip(todo, scores):
        r["hhem"] = round(sc, 4)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), "utf-8")
    print(f"scored {len(todo)} answers -> {path}")


if __name__ == "__main__":
    main()
