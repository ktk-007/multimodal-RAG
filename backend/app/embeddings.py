"""Embedding models.

Default: nomic-embed-text-v1.5 + nomic-embed-vision-v1.5 (quantized ONNX, ~230 MB
together). They share a single 768-d space, so one text query vector searches both
text chunks and images. `hash` is a dependency-free fallback used in tests.
"""

from __future__ import annotations

import hashlib
import re
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

from .config import get_settings

DIM_HASH = 256
_TOKEN = re.compile(r"[a-z0-9]+")


def _normalize(m: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return (m / n).astype(np.float32)


class Embedder:
    dim: int

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...
    def embed_images(self, paths: list[Path]) -> np.ndarray: ...
    def rerank(self, query: str, docs: list[str]) -> list[float] | None:
        return None


class HashEmbedder(Embedder):
    """Bag-of-words feature hashing. Deterministic, offline, good enough for tests."""

    dim = DIM_HASH

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        for tok in _TOKEN.findall(text.lower()):
            h = int(hashlib.md5(tok.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0 if (h >> 8) & 1 else -1.0
        return v

    def embed_documents(self, texts):
        return _normalize(np.stack([self._vec(t) for t in texts])) if texts else np.zeros((0, self.dim), np.float32)

    def embed_query(self, text):
        return self.embed_documents([text])[0]

    def embed_images(self, paths):
        from PIL import Image

        out = []
        for p in paths:
            with Image.open(p) as im:
                small = np.asarray(im.convert("RGB").resize((8, 8)), dtype=np.float32).ravel()
            v = np.zeros(self.dim, dtype=np.float32)
            v[: small.size] = small[: self.dim]
            out.append(v)
        return _normalize(np.stack(out)) if out else np.zeros((0, self.dim), np.float32)


class FastEmbedder(Embedder):
    def __init__(self) -> None:
        from fastembed import ImageEmbedding, TextEmbedding

        s = get_settings()
        cache = str(s.data_dir / "models")
        self._s = s
        th = s.embed_threads or None
        self._text = TextEmbedding(s.text_embed_model, cache_dir=cache, threads=th)
        self._image = ImageEmbedding(s.image_embed_model, cache_dir=cache, threads=th) if s.image_embed_model else None
        self._reranker = None
        if s.reranker_model:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._reranker = TextCrossEncoder(s.reranker_model, cache_dir=cache, threads=th)
        self._cap_tokens(s.embed_max_tokens)
        self.dim = len(next(iter(self._text.embed(["probe"]))))
        self._lock = threading.Lock()  # ONNX sessions are not re-entrant-friendly on all builds

    def _cap_tokens(self, n: int) -> None:
        """nomic-embed accepts 8192 tokens; one token-dense table chunk can then need several GB of
        attention memory on CPU. Chunks are ~300 tokens, so capping at 512 loses nothing for text."""
        tok = getattr(getattr(self._text, "model", None), "tokenizer", None)
        if tok is not None and n > 0:
            tok.enable_truncation(max_length=n)

    def embed_documents(self, texts):
        if not texts:
            return np.zeros((0, self.dim), np.float32)
        p = self._s.text_doc_prefix
        with self._lock:
            return _normalize(np.array(list(self._text.embed([p + t for t in texts], batch_size=8))))

    def embed_query(self, text):
        with self._lock:
            v = np.array(list(self._text.embed([self._s.text_query_prefix + text])))
        return _normalize(v)[0]

    def embed_images(self, paths):
        if not paths or self._image is None:
            return np.zeros((0, self.dim), np.float32)
        with self._lock:
            return _normalize(np.array(list(self._image.embed([str(p) for p in paths], batch_size=8))))

    def rerank(self, query, docs):
        if not self._reranker or not docs:
            return None
        with self._lock:
            return [float(x) for x in self._reranker.rerank(query, docs)]


@lru_cache
def get_embedder() -> Embedder:
    backend = get_settings().embed_backend.lower()
    if backend == "hash":
        return HashEmbedder()
    return FastEmbedder()
