from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ..store import Item

URL_RE = re.compile(r"https?://[^\s<>()\"'\]]+[^\s<>()\"'\].,;:!?]")
FIG_CAPTION_RE = re.compile(r"^\s*(fig(ure)?|chart|graph|diagram|plot|exhibit|image|photo)\.?\s*[\dIVX]+", re.I)
TABLE_CAPTION_RE = re.compile(r"^\s*(table|tab\.)\s*[\dIVX]+", re.I)


@dataclass
class Parsed:
    title: str
    source_type: str
    pages: int = 0
    items: list[Item] = field(default_factory=list)
    # item id -> absolute image path, for items that should get an image embedding
    images: dict[str, Path] = field(default_factory=dict)


def new_id() -> str:
    return uuid.uuid4().hex[:16]


def clean(text: str) -> str:
    text = text.replace("­", "").replace("\x00", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # de-hyphenate line breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Split on paragraph, then sentence boundaries into ~size character chunks."""
    text = clean(text)
    if not text:
        return []
    if len(text) <= size:
        return [text]
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    pieces: list[str] = []
    for p in paras:
        if len(p) <= size:
            pieces.append(p)
        else:
            sents = re.split(r"(?<=[.!?])\s+", p)
            buf = ""
            for s in sents:
                while len(s) > size:  # pathological: no sentence breaks
                    pieces.append(s[:size])
                    s = s[size - overlap :]
                if len(buf) + len(s) + 1 > size and buf:
                    pieces.append(buf)
                    buf = ""
                buf = f"{buf} {s}".strip()
            if buf:
                pieces.append(buf)
    chunks: list[str] = []
    cur = ""
    for p in pieces:
        if cur and len(cur) + len(p) + 2 > size:
            chunks.append(cur)
            tail = cur[-overlap:] if overlap else ""
            tail = tail[tail.find(" ") + 1 :] if " " in tail else tail
            cur = f"{tail}\n\n{p}".strip() if tail else p
        else:
            cur = f"{cur}\n\n{p}".strip() if cur else p
    if cur:
        chunks.append(cur)
    return chunks


def table_to_markdown(rows: list[list[str]]) -> str:
    rows = [[(c or "").replace("\n", " ").replace("|", "\\|").strip() for c in r] for r in rows if r]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    head, body = rows[0], rows[1:]
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * width]
    out += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(out)


def table_to_html(rows: list[list[str]]) -> str:
    import html

    rows = [[html.escape((c or "").strip()) for c in r] for r in rows if r]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    head = "".join(f"<th>{c}</th>" for c in rows[0])
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows[1:])
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
