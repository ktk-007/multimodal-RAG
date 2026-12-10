"""Background ingestion jobs: parse -> (optional) caption figures -> embed -> index."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..config import get_settings
from ..embeddings import get_embedder
from ..store import Document, get_store
from .common import Parsed, chunk_text, new_id

log = logging.getLogger(__name__)

PDF_LIKE = {".pdf", ".epub", ".xps", ".mobi", ".fb2", ".cbz"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".json", ".rst", ".log"}
HTML_EXT = {".html", ".htm"}
SUPPORTED = PDF_LIKE | IMAGE_EXT | TEXT_EXT | HTML_EXT


@dataclass
class Job:
    id: str
    source: str
    collection: str
    status: str = "queued"  # queued | running | done | error
    progress: float = 0.0
    message: str = "Waiting"
    doc_id: str | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)


class Ingestor:
    def __init__(self) -> None:
        # One job at a time keeps a laptop responsive; raise for servers.
        self.pool = ThreadPoolExecutor(max_workers=get_settings().ingest_workers)
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    # ---------- public ----------
    def submit_file(self, path: Path, filename: str, collection: str) -> Job:
        job = self._new_job(filename, collection)
        self.pool.submit(self._run, job, lambda j, did: self._parse_file(j, path, filename, did))
        return job

    def submit_url(self, url: str, collection: str) -> Job:
        job = self._new_job(url, collection)
        self.pool.submit(self._run, job, lambda j, did: self._parse_url(url, did))
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def list(self, collection: str | None = None) -> list[dict]:
        jobs = sorted(self.jobs.values(), key=lambda j: j.created_at, reverse=True)
        return [asdict(j) for j in jobs if collection is None or j.collection == collection][:50]

    # ---------- internals ----------
    def _new_job(self, source: str, collection: str) -> Job:
        job = Job(id=new_id(), source=source, collection=collection)
        with self._lock:
            self.jobs[job.id] = job
            # keep memory bounded
            if len(self.jobs) > 500:
                for old in sorted(self.jobs.values(), key=lambda j: j.created_at)[:100]:
                    self.jobs.pop(old.id, None)
        return job

    def _parse_file(self, job: Job, path: Path, filename: str, doc_id: str) -> Parsed:
        s = get_settings()
        ext = Path(filename).suffix.lower()
        title = Path(filename).stem.replace("_", " ").replace("-", " ").strip() or filename
        # keep the original so pages can be rendered for citation previews
        keep = s.uploads_dir / f"{doc_id}{ext}"
        shutil.copyfile(path, keep)
        if ext in PDF_LIKE:
            from .pdf import parse_pdf

            return parse_pdf(keep, doc_id, title)
        if ext in HTML_EXT:
            from .web import parse_html

            return parse_html(keep.read_text("utf-8", errors="ignore"), f"file://{filename}", doc_id)
        if ext in IMAGE_EXT:
            return self._parse_image(keep, doc_id, title)
        if ext in TEXT_EXT:
            text = keep.read_text("utf-8", errors="ignore")
            p = Parsed(title=title, source_type="text")
            from ..store import Item

            for c in chunk_text(text, s.chunk_chars, s.chunk_overlap):
                p.items.append(Item(id=new_id(), doc_id=doc_id, kind="text", text=c))
            return p
        raise ValueError(f"Unsupported file type: {ext}")

    def _parse_image(self, path: Path, doc_id: str, title: str) -> Parsed:
        from PIL import Image

        from ..store import Item

        s = get_settings()
        out_dir = s.assets_dir / doc_id
        out_dir.mkdir(parents=True, exist_ok=True)
        iid = new_id()
        out = out_dir / f"img-{iid}.png"
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((2000, 2000))
            im.save(out, "PNG")
        p = Parsed(title=title, source_type="image")
        p.items.append(
            Item(id=iid, doc_id=doc_id, kind="image", text=title, asset=f"{doc_id}/{out.name}",
                 meta=json.dumps({"caption": title, "context": "", "figure": "upload"}))
        )
        p.images[iid] = out
        return p

    def _parse_url(self, url: str, doc_id: str) -> Parsed:
        from .web import fetch, parse_html

        html, final_url = fetch(url)
        if not html.strip():
            raise ValueError("Empty page")
        return parse_html(html, final_url, doc_id)

    def _run(self, job: Job, parse_fn) -> None:
        s = get_settings()
        store = get_store()
        emb = get_embedder()
        doc_id = new_id()
        job.status, job.message, job.progress = "running", "Parsing", 0.05
        try:
            existing = store.find_by_source(job.source, job.collection)
            parsed: Parsed = parse_fn(job, doc_id)
            if not parsed.items:
                raise ValueError("No extractable content found (scanned PDF without text? try OCR first)")
            for it in parsed.items:
                it.collection = job.collection
            job.progress = 0.35

            if s.caption_images and parsed.images:
                self._caption(job, parsed)

            job.message, job.progress = f"Embedding {len(parsed.items)} items", 0.6
            text_vecs = emb.embed_documents([it.text[:4000] for it in parsed.items])
            img_ids = [it.id for it in parsed.items if it.id in parsed.images]
            img_vecs_list = emb.embed_images([parsed.images[i] for i in img_ids]) if img_ids else []
            img_map = {i: v for i, v in zip(img_ids, img_vecs_list)}
            job.progress = 0.85

            job.message = "Indexing"
            if existing:  # re-ingesting the same file/URL replaces the old version
                store.delete_document(existing["id"])
            store.add_items(parsed.items, text_vecs, [img_map.get(it.id) for it in parsed.items])
            counts: dict[str, int] = {}
            for it in parsed.items:
                counts[it.kind] = counts.get(it.kind, 0) + 1
            store.upsert_document(
                Document(
                    id=doc_id, title=parsed.title[:300], source=job.source, source_type=parsed.source_type,
                    pages=parsed.pages, created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    counts=counts, collection=job.collection,
                )
            )
            store.refresh_indexes()
            job.doc_id = doc_id
            job.status, job.progress = "done", 1.0
            job.message = ", ".join(f"{v} {k}{'s' if v != 1 else ''}" for k, v in counts.items())
        except Exception as e:  # noqa: BLE001
            log.error("Ingestion failed for %s: %s\n%s", job.source, e, traceback.format_exc())
            shutil.rmtree(s.assets_dir / doc_id, ignore_errors=True)
            for f in s.uploads_dir.glob(f"{doc_id}.*"):
                f.unlink(missing_ok=True)
            job.status, job.error, job.message = "error", str(e)[:500], "Failed"

    def _caption(self, job: Job, parsed: Parsed) -> None:
        from .. import llm

        items = {it.id: it for it in parsed.items}
        total = len(parsed.images)
        for n, (iid, path) in enumerate(parsed.images.items(), 1):
            job.message = f"Describing figures {n}/{total}"
            job.progress = 0.35 + 0.25 * n / total
            it = items[iid]
            try:
                meta = json.loads(it.meta)
                desc = llm.caption_image(path, meta.get("context", "") or it.text)
                if desc:
                    meta["description"] = desc
                    it.meta = json.dumps(meta)
                    it.text = f"{desc}\n{it.text}".strip()
            except Exception as e:  # noqa: BLE001 - captioning is an optional enhancement
                log.warning("Captioning failed for %s: %s", path, e)
                return  # LLM unavailable: skip the rest quickly


_ingestor: Ingestor | None = None


def get_ingestor() -> Ingestor:
    global _ingestor
    if _ingestor is None:
        _ingestor = Ingestor()
    return _ingestor
