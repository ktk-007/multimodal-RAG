"""LLM clients with streaming and optional image input.

- ollama: free local models (default)
- openai: any OpenAI-compatible /v1/chat/completions server (vLLM, LM Studio,
  llama.cpp server, TGI, or a hosted provider)
"""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from pathlib import Path

import httpx

from .config import get_settings


class LLMError(RuntimeError):
    pass


def _client(timeout: float | None = None) -> httpx.Client:
    s = get_settings()
    return httpx.Client(base_url=s.ollama_url.rstrip("/"), timeout=timeout or s.llm_timeout_s)


def status() -> dict:
    s = get_settings()
    if s.llm_provider == "openai":
        return _openai_status()
    try:
        with _client(timeout=3) as c:
            tags = c.get("/api/tags").json().get("models", [])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "model": s.llm_model, "error": f"Ollama not reachable at {s.ollama_url}: {e}"}
    names = {m.get("name") for m in tags} | {m.get("model") for m in tags}
    has = s.llm_model in names or f"{s.llm_model}:latest" in names
    return {
        "ok": has,
        "model": s.llm_model,
        "available": sorted(n for n in names if n),
        "error": None if has else f"Model '{s.llm_model}' is not pulled. Run: ollama pull {s.llm_model}",
    }


def _encode(paths: list[Path]) -> list[str]:
    return [base64.b64encode(p.read_bytes()).decode() for p in paths if p.exists()]


def chat_stream(messages: list[dict], images: list[Path] | None = None) -> Iterator[str]:
    """Yield text deltas. `images` are attached to the last user message."""
    if get_settings().llm_provider == "openai":
        yield from _openai_stream(messages, images)
    else:
        yield from _ollama_stream(messages, images)


def _ollama_stream(messages: list[dict], images: list[Path] | None = None) -> Iterator[str]:
    s = get_settings()
    msgs = [dict(m) for m in messages]
    if images:
        msgs[-1]["images"] = _encode(images)
    body = {
        "model": s.llm_model,
        "messages": msgs,
        "stream": True,
        "think": False,
        "options": {"temperature": s.llm_temperature, "num_ctx": s.llm_num_ctx},
    }
    try:
        with _client() as c, c.stream("POST", "/api/chat", json=body) as r:
            if r.status_code >= 400:
                r.read()
                detail = r.text[:300]
                if images and ("image" in detail.lower() or "vision" in detail.lower()):
                    # Text-only model: retry without images.
                    yield from _ollama_stream(messages, None)
                    return
                raise LLMError(f"Ollama error {r.status_code}: {detail}")
            for line in r.iter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if data.get("error"):
                    raise LLMError(data["error"])
                delta = (data.get("message") or {}).get("content", "")
                if delta:
                    yield delta
                if data.get("done"):
                    break
    except httpx.HTTPError as e:
        raise LLMError(f"Cannot reach Ollama at {s.ollama_url} ({e.__class__.__name__}). Is it running?") from e


# ---------------- OpenAI-compatible ----------------
def _openai_client(timeout: float | None = None) -> httpx.Client:
    s = get_settings()
    headers = {"Authorization": f"Bearer {s.openai_api_key}"} if s.openai_api_key else {}
    return httpx.Client(base_url=s.openai_base_url.rstrip("/"), headers=headers, timeout=timeout or s.llm_timeout_s)


def _openai_status() -> dict:
    s = get_settings()
    try:
        with _openai_client(timeout=5) as c:
            r = c.get("/models")
            r.raise_for_status()
            names = [m.get("id") for m in r.json().get("data", [])]
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "model": s.llm_model, "error": f"LLM server not reachable at {s.openai_base_url}: {e}"}
    m = s.llm_model
    ok = not names or any(n == m or str(n).endswith("/" + m) for n in names)
    return {"ok": ok, "model": s.llm_model, "available": names,
            "error": None if ok else f"Model '{s.llm_model}' not served by {s.openai_base_url}"}


def _openai_stream(messages: list[dict], images: list[Path] | None = None) -> Iterator[str]:
    s = get_settings()
    msgs = [dict(m) for m in messages]
    if images:
        parts: list[dict] = [{"type": "text", "text": msgs[-1]["content"]}]
        for b64 in _encode(images):
            parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
        msgs[-1]["content"] = parts
    body = {"model": s.llm_model, "messages": msgs, "stream": True, "temperature": s.llm_temperature}
    try:
        with _openai_client() as c, c.stream("POST", "/chat/completions", json=body) as r:
            if r.status_code >= 400:
                r.read()
                if images and r.status_code in (400, 422):
                    yield from _openai_stream(messages, None)  # text-only model
                    return
                raise LLMError(f"LLM server error {r.status_code}: {r.text[:300]}")
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                chunk = json.loads(data)
                for ch in chunk.get("choices", []):
                    delta = (ch.get("delta") or {}).get("content")
                    if delta:
                        yield delta
    except httpx.HTTPError as e:
        raise LLMError(f"Cannot reach LLM server at {s.openai_base_url} ({e.__class__.__name__})") from e


def complete(prompt: str, images: list[Path] | None = None) -> str:
    return "".join(chat_stream([{"role": "user", "content": prompt}], images))


CAPTION_PROMPT = (
    "Describe this figure for a search index in 2-4 sentences. If it is a chart or graph, "
    "state the chart type, what the axes/legend show, the key values and the main trend. "
    "If it is a table or diagram, summarise its structure and key content. Context from the "
    "document: {context}"
)


def caption_image(path: Path, context: str = "") -> str:
    return complete(CAPTION_PROMPT.format(context=context[:500] or "none"), [path]).strip()
