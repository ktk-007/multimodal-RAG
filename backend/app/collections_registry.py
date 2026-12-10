"""Collections: isolated knowledge bases (one per website, team or customer), each with
its own public widget key, allowed origins and branding."""

from __future__ import annotations

import json
import re
import secrets
import threading
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from .config import get_settings

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_brand() -> dict[str, Any]:
    s = get_settings()
    return {
        "app_name": s.app_name,
        "primary_color": s.brand_color,
        "logo_url": "",
        "welcome": "Ask me anything about the documents in this knowledge base.",
        "placeholder": "Ask a question…",
    }


class Collections:
    def __init__(self) -> None:
        self.path = get_settings().data_dir / "collections.json"
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, Any]] = (
            json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        )
        if "default" not in self._data:
            self.create("default", "Default")

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2), "utf-8")
        tmp.replace(self.path)

    def list(self) -> list[dict]:
        return list(self._data.values())

    def get(self, name: str) -> dict | None:
        return self._data.get(name)

    def create(self, name: str, title: str = "", allowed_origins: list[str] | None = None,
               brand: dict | None = None) -> dict:
        if not NAME_RE.match(name):
            raise ValueError("Collection name must be lowercase letters, digits, '-' or '_' (max 63)")
        with self._lock:
            if name in self._data:
                raise ValueError(f"Collection '{name}' already exists")
            self._data[name] = {
                "name": name,
                "title": title or name,
                "public_key": "pk_" + secrets.token_urlsafe(24),
                "allowed_origins": allowed_origins or [],
                "brand": {**default_brand(), **(brand or {})},
                "created_at": _now(),
            }
            self._save()
            return self._data[name]

    def update(self, name: str, title: str | None = None, allowed_origins: list[str] | None = None,
               brand: dict | None = None) -> dict:
        with self._lock:
            c = self._data[name]
            if title is not None:
                c["title"] = title
            if allowed_origins is not None:
                c["allowed_origins"] = allowed_origins
            if brand:
                c["brand"] = {**c["brand"], **brand}
            self._save()
            return c

    def rotate_key(self, name: str) -> dict:
        with self._lock:
            self._data[name]["public_key"] = "pk_" + secrets.token_urlsafe(24)
            self._save()
            return self._data[name]

    def delete(self, name: str) -> None:
        if name == "default":
            raise ValueError("The default collection cannot be deleted")
        with self._lock:
            self._data.pop(name)
            self._save()

    def by_public_key(self, key: str) -> dict | None:
        return next((c for c in self._data.values() if secrets.compare_digest(c["public_key"], key)), None)


@lru_cache
def get_collections() -> Collections:
    return Collections()
