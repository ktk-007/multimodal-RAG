"""LLM-as-judge for answer correctness, abstention and groundedness, using a FREE local model.

The judge is a different (larger) model family than the generator to limit self-preference.
Default: qwen3:8b via Ollama (`ollama pull qwen3:8b`). Any OpenAI-compatible server works too.

  python eval/judge.py --name baseline        # reads results/baseline.jsonl, writes results/baseline.judged.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "qwen3:8b")
OLLAMA = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")

CORRECTNESS = """You are grading a document question-answering system against a gold answer.

Question: {question}
Gold answer: {gold}
System answer: {answer}

Choose exactly one label:
- "correct": the system answer clearly gives the gold answer. Wording, rounding, units, number formats and list order may differ; extra correct detail is fine.
- "partial": gives only part of the gold answer (e.g. some list items), or the right answer mixed with wrong claims.
- "incorrect": commits to a different or wrong answer.
- "abstained": says the documents do not contain the answer / it cannot answer, without committing to an answer.
If the gold answer says the question is NOT answerable: use "abstained" when the system declines or says the information is not in the documents, and "incorrect" when it gives a substantive answer anyway.

Reply with JSON only: {{"label": "correct|partial|incorrect|abstained", "reason": "<one short sentence>"}}"""

GROUNDED = """You check whether an AI answer is fully supported by the sources it was given.

Sources:
{sources}

Answer:
{answer}

Is every factual claim in the answer supported by the sources? Ignore citation markers like [2] and ignore
statements that only say something is not in the sources. Images are shown only as their text descriptions.
Labels: "supported" (all claims supported), "partial" (some claims unsupported), "unsupported" (main claim unsupported or contradicted).

Reply with JSON only: {{"label": "supported|partial|unsupported", "unsupported_claims": ["..."]}}"""


def ask(prompt: str) -> dict:
    body = {"model": JUDGE_MODEL, "messages": [{"role": "user", "content": prompt}], "stream": False,
            "think": False, "format": "json", "options": {"temperature": 0, "num_ctx": 16384}}
    r = httpx.post(f"{OLLAMA}/api/chat", json=body, timeout=600)
    r.raise_for_status()
    txt = r.json()["message"]["content"]
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        return json.loads(m.group(0) if m else txt)
    except json.JSONDecodeError:
        return {"label": "parse_error", "raw": txt[:300]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="baseline")
    a = ap.parse_args()
    src = ROOT / "results" / f"{a.name}.jsonl"
    dst = ROOT / "results" / f"{a.name}.judged.jsonl"
    done = {}
    if dst.exists():
        done = {json.loads(line)["id"]: line for line in dst.read_text("utf-8").splitlines() if line.strip()}
    rows = [json.loads(line) for line in src.read_text("utf-8").splitlines() if line.strip()]
    with open(dst, "a", encoding="utf-8") as f:
        for i, r in enumerate(rows, 1):
            if r["id"] in done:
                continue
            gold = " | ".join(r["answers"]) if r["answerable"] else "The question is NOT answerable from the document."
            c = ask(CORRECTNESS.format(question=r["question"], gold=gold, answer=r.get("answer", "")))
            r["judge_correctness"] = c
            if c.get("label") != "abstained" and r.get("context_text"):
                ctx = "\n\n".join(f"[{s['n']}] ({s['kind']}, p.{s['page']})\n{s['text']}" for s in r["context_text"])
                r["judge_grounded"] = ask(GROUNDED.format(sources=ctx[:40000], answer=r.get("answer", "")))
            r["judge_model"] = JUDGE_MODEL
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            if i % 10 == 0:
                print(f"judged {i}/{len(rows)}", flush=True)
    print("wrote", dst)


if __name__ == "__main__":
    main()
