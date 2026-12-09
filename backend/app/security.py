"""API keys, per-collection origin checks, CORS and a small rate limiter."""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from .collections_registry import get_collections
from .config import get_settings


@dataclass
class Principal:
    role: str  # "admin" | "public"
    collection: str | None = None  # fixed collection for public keys

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    def resolve_collection(self, requested: str | None) -> str:
        if self.role == "public":
            return self.collection or "default"
        name = requested or "default"
        if not get_collections().get(name):
            raise HTTPException(404, f"Collection '{name}' not found")
        return name


def _extract_key(request: Request) -> str:
    key = request.headers.get("x-api-key", "")
    if not key:
        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            key = auth[7:].strip()
    return key or request.query_params.get("key", "")


def _origin_allowed(origin: str | None, allowed: list[str]) -> bool:
    if not allowed or "*" in allowed:
        return True
    if not origin:
        return True  # server-to-server calls carry no Origin
    return origin.rstrip("/") in {a.rstrip("/") for a in allowed}


_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Admin key or a collection public key (pk_...)")


def get_principal(request: Request, _key: str | None = Security(_api_key_header)) -> Principal:
    s = get_settings()
    key = _extract_key(request)
    if s.admin_api_key and key and secrets.compare_digest(key, s.admin_api_key):
        return Principal("admin")
    if key.startswith("pk_"):
        col = get_collections().by_public_key(key)
        if col:
            if not _origin_allowed(request.headers.get("origin"), col["allowed_origins"]):
                raise HTTPException(403, "Origin not allowed for this key")
            _rate_limit(request, col["name"])
            return Principal("public", col["name"])
        raise HTTPException(401, "Invalid API key")
    if not s.admin_api_key:
        return Principal("admin")  # dev mode
    raise HTTPException(401, "Missing or invalid API key")


def require_admin(p: Principal = Depends(get_principal)) -> Principal:
    if not p.is_admin:
        raise HTTPException(403, "Admin API key required")
    return p


# ---------------- rate limiting (public keys only) ----------------
_buckets: dict[str, tuple[float, float]] = {}
_bucket_lock = threading.Lock()


def _rate_limit(request: Request, collection: str) -> None:
    per_min = get_settings().public_rate_limit_per_min
    if per_min <= 0:
        return
    ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (
        request.client.host if request.client else "?"
    )
    k = f"{collection}:{ip}"
    now = time.monotonic()
    with _bucket_lock:
        tokens, last = _buckets.get(k, (float(per_min), now))
        tokens = min(per_min, tokens + (now - last) * per_min / 60.0)
        if tokens < 1:
            raise HTTPException(429, "Too many requests, slow down")
        _buckets[k] = (tokens - 1, now)
        if len(_buckets) > 50_000:
            _buckets.clear()


# ---------------- CORS ----------------
class DynamicCORS(BaseHTTPMiddleware):
    """CORS where the allowed origins are the global list plus every collection's
    widget origins, so new sites can be added at runtime without a restart."""

    def _allowed(self, origin: str) -> bool:
        s = get_settings()
        globals_ = [o.strip() for o in s.cors_origins.split(",") if o.strip()]
        if "*" in globals_:
            return True
        origins = set(globals_)
        for c in get_collections().list():
            if "*" in c["allowed_origins"]:
                return True
            origins.update(c["allowed_origins"])
        return origin.rstrip("/") in {o.rstrip("/") for o in origins}

    async def dispatch(self, request, call_next):
        origin = request.headers.get("origin")
        if request.method == "OPTIONS" and origin and request.headers.get("access-control-request-method"):
            if not self._allowed(origin):
                return Response(status_code=403)
            return Response(status_code=204, headers=self._headers(origin) | {
                "Access-Control-Allow-Methods": "GET, POST, PATCH, DELETE, OPTIONS",
                "Access-Control-Allow-Headers": request.headers.get("access-control-request-headers", "*"),
                "Access-Control-Max-Age": "600",
            })
        response = await call_next(request)
        if origin and self._allowed(origin):
            for k, v in self._headers(origin).items():
                response.headers[k] = v
        return response

    @staticmethod
    def _headers(origin: str) -> dict[str, str]:
        return {"Access-Control-Allow-Origin": origin, "Vary": "Origin"}
