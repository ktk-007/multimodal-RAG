"""Embedded storage: one LanceDB table for every retrievable item plus a small JSON
registry of documents. No database server is needed."""

from __future__ import annotations

import json
import re
import shutil
import threading
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any

import lancedb
import pyarrow as pa
from lancedb.index import FTS

from .config import get_settings
from .embeddings import get_embedder

TABLE = "items"
_SAFE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _safe(value: str) -> str:
    """Identifiers are interpolated into filter SQL, so only allow a strict charset."""
    if not _SAFE.match(value or ""):
        raise ValueError(f"Invalid identifier: {value!r}")
    return value
KINDS = ("text", "table", "image", "link")


@dataclass
class Item:
    id: str
    doc_id: str
    kind: str  # text | table | image | link
    text: str  # searchable text (chunk, table markdown, figure caption + context, link anchor)
    page: int = 0  # 1-based page for PDFs, 0 for web pages
    content: str = ""  # table HTML, or link URL
    asset: str = ""  # relative path of an image file under data/assets
    bbox: str = ""  # "x0,y0,x1,y1" on the page, when known
    meta: str = "{}"  # JSON blob for extras
    collection: str = "default"


@dataclass
class Document:
    id: str
    title: str
    source: str  # file name or URL
    source_type: str  # pdf | web | image | text
    pages: int = 0
    created_at: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    status: str = "ready"
    collection: str = "default"


class Store:
    def __init__(self) -> None:
        s = get_settings()
        self.s = s
        self.db = lancedb.connect(str(s.db_dir))
        self.dim = get_embedder().dim
        self._lock = threading.RLock()
        self._docs_path = s.data_dir / "documents.json"
        self._docs: dict[str, dict[str, Any]] = (
            json.loads(self._docs_path.read_text("utf-8")) if self._docs_path.exists() else {}
        )
        self.table = self._open_table()

    # ---------- table ----------
    def _schema(self) -> pa.Schema:
        return pa.schema(
            [
                pa.field("id", pa.string()),
                pa.field("doc_id", pa.string()),
                pa.field("collection", pa.string()),
                pa.field("kind", pa.string()),
                pa.field("text", pa.string()),
                pa.field("page", pa.int32()),
                pa.field("content", pa.string()),
                pa.field("asset", pa.string()),
                pa.field("bbox", pa.string()),
                pa.field("meta", pa.string()),
                pa.field("vector", pa.list_(pa.float32(), self.dim)),
                pa.field("img_vector", pa.list_(pa.float32(), self.dim)),
            ]
        )

    def _open_table(self):
        names = list(self.db.list_tables().tables) if hasattr(self.db.list_tables(), "tables") else list(self.db.list_tables())
        if TABLE in names:
            tbl = self.db.open_table(TABLE)
            vec_type = tbl.schema.field("vector").type
            if getattr(vec_type, "list_size", self.dim) == self.dim and "collection" in tbl.schema.names:
                return tbl
            # Embedding model changed: the old index is unusable. Start fresh.
            self.db.drop_table(TABLE)
            self._docs = {}
            self._save_docs()
        tbl = self.db.create_table(TABLE, schema=self._schema())
        tbl.create_index("text", config=FTS(), replace=True)
        return tbl

    def add_items(self, items: list[Item], text_vecs, img_vecs) -> None:
        if not items:
            return
        zero = [0.0] * self.dim
        rows = []
        for it, tv, iv in zip(items, text_vecs, img_vecs):
            r = asdict(it)
            r["vector"] = list(map(float, tv))
            r["img_vector"] = list(map(float, iv)) if iv is not None else zero
            rows.append(r)
        with self._lock:
            self.table.add(rows)

    def refresh_indexes(self) -> None:
        """Fold new rows into the full-text index (new rows are searchable before this,
        just more slowly)."""
        with self._lock:
            try:
                self.table.optimize()
            except Exception:  # noqa: BLE001 - optimisation is best-effort
                pass

    def count(self) -> int:
        return self.table.count_rows()

    # ---------- search ----------
    @staticmethod
    def _where(kinds: tuple[str, ...] | None, doc_ids: list[str] | None, collection: str | None = None) -> str | None:
        parts = []
        if collection is not None:
            parts.append(f"collection = '{_safe(collection)}'")
        if kinds:
            parts.append("kind IN (" + ",".join(f"'{k}'" for k in kinds) + ")")
        if doc_ids:
            parts.append("doc_id IN (" + ",".join(f"'{_safe(d)}'" for d in doc_ids) + ")")
        return " AND ".join(parts) or None

    def vector_search(self, vec, collection: str, column="vector", kinds=None, doc_ids=None, limit=30) -> list[dict]:
        q = self.table.search(list(map(float, vec)), vector_column_name=column).metric("cosine").limit(limit)
        w = self._where(kinds, doc_ids, collection)
        if w:
            q = q.where(w, prefilter=True)
        return q.to_list()

    def text_search(self, query: str, collection: str, kinds=None, doc_ids=None, limit=30) -> list[dict]:
        q = self.table.search(query, query_type="fts").limit(limit)
        w = self._where(kinds, doc_ids, collection)
        if w:
            q = q.where(w, prefilter=True)
        try:
            return q.to_list()
        except Exception:  # noqa: BLE001 - FTS can reject odd syntax; fall back to vectors only
            return []

    def get_items(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        safe = ",".join(f"'{_safe(i)}'" for i in ids)
        return self.table.search().where(f"id IN ({safe})").limit(len(ids)).to_list()

    def items_for_doc(self, doc_id: str, kind: str | None = None, limit: int = 1000) -> list[dict]:
        w = self._where((kind,) if kind else None, [doc_id])
        return self.table.search().where(w).limit(limit).to_list()

    # ---------- documents ----------
    def _save_docs(self) -> None:
        tmp = self._docs_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._docs, indent=2), "utf-8")
        tmp.replace(self._docs_path)

    def upsert_document(self, doc: Document) -> None:
        with self._lock:
            self._docs[doc.id] = asdict(doc)
            self._save_docs()

    def list_documents(self, collection: str | None = None) -> list[dict]:
        docs = [d for d in self._docs.values() if collection is None or d.get("collection") == collection]
        return sorted(docs, key=lambda d: d.get("created_at", ""), reverse=True)

    def get_document(self, doc_id: str) -> dict | None:
        return self._docs.get(doc_id)

    def find_by_source(self, source: str, collection: str) -> dict | None:
        return next((d for d in self._docs.values() if d["source"] == source and d.get("collection") == collection), None)

    def delete_collection_docs(self, collection: str) -> int:
        ids = [d["id"] for d in self.list_documents(collection)]
        for i in ids:
            self.delete_document(i)
        return len(ids)

    def delete_document(self, doc_id: str) -> bool:
        with self._lock:
            if doc_id not in self._docs:
                return False
            self.table.delete(f"doc_id = '{_safe(doc_id)}'")
            self._docs.pop(doc_id)
            self._save_docs()
        shutil.rmtree(self.s.assets_dir / doc_id, ignore_errors=True)
        return True


@lru_cache
def get_store() -> Store:
    return Store()
