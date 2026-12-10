"""Hybrid multimodal retrieval.

1. Dense (text vectors) + BM25 keyword search over every item -> reciprocal rank fusion
2. Cross-encoder rerank of the fused candidates (tiny ONNX model)
3. Visual search: the query's text vector against image vectors (shared space)
4. Per-type quotas so images, tables and links surface next to text
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import get_settings
from .embeddings import get_embedder
from .store import get_store

RRF_K = 60
INTENT = {
    "table": re.compile(r"\b(table|tables|tabular|spreadsheet|rows?|columns?)\b", re.I),
    "image": re.compile(r"\b(chart|charts|graph|graphs|plot|figure|fig|diagram|image|images|picture|photo|photos|visual|illustration|map)s?\b", re.I),
    "link": re.compile(r"\b(link|links|url|urls|website|webpage|site|reference|references|source page)\b", re.I),
}


@dataclass
class Hit:
    row: dict
    score: float = 0.0
    rerank: float | None = None
    visual_rank: int | None = None
    visual_sim: float | None = None
    sources: set[str] = field(default_factory=set)


def _rrf(lists: list[list[dict]], weights: list[float] | None = None) -> dict[str, Hit]:
    hits: dict[str, Hit] = {}
    for li, rows in enumerate(lists):
        w = weights[li] if weights else 1.0
        for rank, row in enumerate(rows):
            h = hits.setdefault(row["id"], Hit(row=row))
            h.score += w / (RRF_K + rank + 1)
    return hits


def retrieve(query: str, collection: str, doc_ids: list[str] | None = None,
             trace: dict | None = None) -> list[dict]:
    """`trace`, if given, receives the full reranked candidate list (used by the eval suite)."""
    s = get_settings()
    store = get_store()
    emb = get_embedder()
    if store.count() == 0:
        return []
    qv = emb.embed_query(query)
    pool = s.candidate_pool

    dense = store.vector_search(qv, collection, doc_ids=doc_ids, limit=pool)
    keyword = store.text_search(query, collection, doc_ids=doc_ids, limit=pool)
    visual = store.vector_search(qv, collection, column="img_vector", kinds=("image",), doc_ids=doc_ids,
                                 limit=max(8, s.top_k_images * 3))

    hits = _rrf([dense, keyword])
    for h in hits.values():
        h.sources.add("text")
    for rank, row in enumerate(visual):
        h = hits.setdefault(row["id"], Hit(row=row))
        h.visual_rank = rank
        h.visual_sim = 1.0 - float(row.get("_distance", 1.0))
        h.sources.add("visual")
        h.score += 1.0 / (RRF_K + rank + 1)

    cands = sorted(hits.values(), key=lambda h: h.score, reverse=True)[: pool + len(visual)]
    scores = emb.rerank(query, [h.row["text"][:1200] for h in cands])
    if scores is not None:
        for h, sc in zip(cands, scores):
            h.rerank = sc

    def key(h: Hit) -> float:
        return h.rerank if h.rerank is not None else h.score * 1000

    ranked = sorted(cands, key=key, reverse=True)
    if trace is not None:
        trace["ranked"] = [(h.row, h.rerank, h.visual_sim) for h in ranked]
    by_kind: dict[str, list[Hit]] = {"text": [], "table": [], "image": [], "link": []}
    for h in ranked:
        by_kind.setdefault(h.row["kind"], []).append(h)

    def relevant(h: Hit) -> bool:
        if h.rerank is None:
            return True
        return h.rerank >= s.min_rerank_score

    def looks_right(h: Hit) -> bool:
        return h.visual_sim is not None and h.visual_sim >= s.visual_min_sim

    picked: list[Hit] = []
    texts = by_kind["text"]
    picked += texts[:1] + [h for h in texts[1:] if relevant(h)][: s.top_k_text - 1]
    wants = {k for k, rx in INTENT.items() if rx.search(query)}

    def media_ok(h: Hit, kind: str, rank: int) -> bool:
        if h.rerank is None or h.rerank >= s.media_min_rerank:
            return True
        return kind in wants and rank == 0 and h.rerank >= s.intent_min_rerank

    picked += [h for i, h in enumerate(by_kind["table"]) if media_ok(h, "table", i)][: s.top_k_tables]
    # images: keep if their caption/context is relevant OR the picture itself matches the query
    imgs = [h for i, h in enumerate(by_kind["image"]) if media_ok(h, "image", i) or looks_right(h)]
    imgs.sort(key=lambda h: (h.rerank if h.rerank is not None else -12) + 100 * (h.visual_sim or 0), reverse=True)
    picked += imgs[: s.top_k_images]
    picked += [h for i, h in enumerate(by_kind["link"])
               if relevant(h) or ("link" in wants and i == 0 and h.rerank >= s.intent_min_rerank)][: s.top_k_links]

    out = []
    for n, h in enumerate(picked, 1):
        out.append(to_source(h.row, n, h))
    return out


def to_source(row: dict, n: int, hit: Hit | None = None) -> dict:
    store = get_store()
    doc = store.get_document(row["doc_id"]) or {}
    try:
        meta = json.loads(row.get("meta") or "{}")
    except json.JSONDecodeError:
        meta = {}
    src = {
        "n": n,
        "id": row["id"],
        "kind": row["kind"],
        "doc_id": row["doc_id"],
        "doc_title": doc.get("title", ""),
        "source": doc.get("source", ""),
        "source_type": doc.get("source_type", ""),
        "page": row.get("page") or 0,
        "text": row["text"],
        "content": row.get("content", ""),
        "asset_url": f"/assets/{row['asset']}" if row.get("asset") else "",
        "page_url": (
            f"/api/documents/{row['doc_id']}/pages/{row['page']}.jpg"
            if row.get("page") and doc.get("source_type") == "pdf" else ""
        ),
        "meta": meta,
        "score": round(hit.rerank if hit and hit.rerank is not None else (hit.score if hit else 0.0), 4),
        "match": sorted(hit.sources) if hit else [],
        "visual_sim": round(hit.visual_sim, 4) if hit and hit.visual_sim is not None else None,
    }
    return src
