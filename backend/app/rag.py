"""Answer generation: retrieved sources -> grounded prompt -> streamed answer with [n] citations."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from . import llm
from .config import get_settings
from .retrieval import retrieve

SYSTEM = """You are a precise assistant that answers questions using ONLY the numbered sources provided.
Sources can be text passages, tables, images/charts (described in words; some are also attached as images) and links.

Rules:
- Cite every claim with the source number in square brackets, e.g. [2] or [1][4]. Never invent source numbers.
- When a table, chart or image supports the answer, cite it so it is shown to the user; read values from tables and charts carefully.
- When the user asks for a link, or a link is the best next step, cite the link source.
- If the sources do not contain the answer, say so plainly and suggest what to upload or ask instead.
- Answer in clear Markdown. Be concise: lead with the direct answer, then supporting detail.
- Answer in the same language as the question."""

STRICT_SYSTEM = """You answer questions using ONLY the numbered sources below. You have no other knowledge.
Sources can be text passages, tables, images/charts (described in words; some are also attached as images) and links.

Rules:
- Every sentence of your answer must be directly supported by a source; cite it in square brackets, e.g. [2] or [1][4].
  Never invent source numbers.
- Do NOT use outside or general knowledge, and do not guess, estimate or fill gaps, even if you think you know the answer.
- If the sources do not clearly contain the answer, reply exactly: "I couldn't find this in the provided documents."
  and optionally one short sentence on what the sources do cover. Do not answer a different question instead.
- Read values from tables and charts carefully and cite them; if the question uses a premise the sources contradict
  or never mention, say so instead of answering.
- Be concise: lead with the direct answer. Answer in the same language as the question."""

NOT_FOUND = "I couldn't find this in the provided documents."

CITE_RE = re.compile(r"\[(\d{1,3})\]")


def _label(src: dict) -> str:
    where = src["doc_title"] or src["source"]
    if src["page"]:
        where += f", p.{src['page']}"
    return f"[{src['n']}] ({src['kind']} from \"{where}\")"


def build_context(sources: list[dict], attached_ids: set[str]) -> str:
    blocks = []
    for s in sources:
        meta = s.get("meta") or {}
        if s["kind"] == "image":
            body = s["text"]
            if s["id"] in attached_ids:
                body = f"(attached as image #{sorted(attached_ids).index(s['id']) + 1})\n{body}"
        elif s["kind"] == "link":
            body = f"{meta.get('anchor', '')}\nURL: {s['content']}\n{meta.get('context', '')}"
        else:
            body = s["text"]
        blocks.append(f"{_label(s)}\n{body.strip()[:3000]}")
    return "\n\n---\n\n".join(blocks)


def _search_query(question: str, history: list[dict]) -> str:
    """Follow-ups like 'and in 2023?' need the previous question for retrieval."""
    prev = [m["content"] for m in history if m.get("role") == "user"]
    if prev and len(question.split()) < 8:
        return f"{prev[-1]} {question}"
    return question


def is_gated(sources: list[dict]) -> bool:
    """True when retrieval found nothing convincing (see MIN_ANSWER_RERANK)."""
    return bool(sources) and max(src["score"] for src in sources) < get_settings().min_answer_rerank


def answer_stream(question: str, collection: str, history: list[dict] | None = None,
                  doc_ids: list[str] | None = None) -> Iterator[dict]:
    history = (history or [])[-6:]
    sources = retrieve(_search_query(question, history), collection, doc_ids)
    if is_gated(sources):
        # Retrieval found nothing convincing: declining is safer than letting the LLM improvise.
        yield {"type": "sources", "sources": sources}
        yield {"type": "token", "text": NOT_FOUND}
        yield {"type": "done", "cited": [], "gated": True}
        return
    yield {"type": "sources", "sources": sources}
    if not sources:
        yield {"type": "token", "text": "I couldn't find anything relevant in this knowledge base yet. "
                                        "Upload documents or add web pages first, then ask again."}
        yield {"type": "done", "cited": []}
        return

    messages, images = build_messages(question, sources, history)
    yield from generate(messages, images, sources)


def build_messages(question: str, sources: list[dict], history: list[dict] | None = None,
                   ) -> tuple[list[dict], list[Path]]:
    """The exact prompt the LLM gets: system rules, recent history, numbered sources (+ image files)."""
    s = get_settings()
    paths: dict[str, Path] = {}
    if s.send_images_to_llm:
        for src in sources:
            if src["kind"] == "image" and src["asset_url"] and len(paths) < s.max_images_to_llm:
                p = s.assets_dir / src["asset_url"].removeprefix("/assets/")
                if p.exists():
                    paths[src["id"]] = p
    attached = set(paths)
    # attachment order must match the "#n" numbering used in build_context
    images = [paths[i] for i in sorted(attached)]

    messages = [{"role": "system", "content": STRICT_SYSTEM if s.strict_grounding else SYSTEM}]
    for m in (history or [])[-6:]:
        if m.get("role") in ("user", "assistant") and m.get("content"):
            messages.append({"role": m["role"], "content": str(m["content"])[:2000]})
    messages.append({
        "role": "user",
        "content": f"Sources:\n\n{build_context(sources, attached)}\n\n---\n\nQuestion: {question}",
    })
    return messages, images


def generate(messages: list[dict], images: list[Path], sources: list[dict]) -> Iterator[dict]:
    """Stream the LLM answer and report which (valid) sources it cited."""
    full = []
    try:
        for delta in llm.chat_stream(messages, images or None):
            full.append(delta)
            yield {"type": "token", "text": delta}
    except llm.LLMError as e:
        yield {"type": "error", "message": str(e)}
    valid = {src["n"] for src in sources}
    cited = sorted({int(n) for n in CITE_RE.findall("".join(full)) if int(n) in valid})
    yield {"type": "done", "cited": cited}
