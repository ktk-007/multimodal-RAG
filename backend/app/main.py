"""FastAPI application: REST + streaming API, static assets, embeddable widget and web UI."""

from __future__ import annotations

import json
import logging
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from . import __version__, llm
from .collections_registry import get_collections
from .config import get_settings
from .ingest.pipeline import SUPPORTED, get_ingestor
from .rag import answer_stream
from .retrieval import retrieve
from .security import DynamicCORS, Principal, get_principal, require_admin
from .store import get_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("mmrag")

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Load models and open the index once, so the first request is fast.
    get_store()
    get_collections()
    log.info("Ready. LLM provider=%s model=%s", settings.llm_provider, settings.llm_model)
    if not settings.admin_api_key:
        log.warning("ADMIN_API_KEY is not set: the API is open (dev mode). Set it before exposing the server.")
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Multimodal RAG API",
    version=__version__,
    description=(
        "Retrieval-augmented generation over PDFs, web pages and images that returns text, tables, "
        "charts, images and links with citations.\n\n"
        "**Auth:** send `X-API-Key: <key>` (or `Authorization: Bearer <key>`). The admin key "
        "(`ADMIN_API_KEY`) can do everything. A collection's public key (`pk_...`) can only chat/search "
        "that collection and is safe to embed in a website."
    ),
)
app.add_middleware(DynamicCORS)

STATIC = Path(__file__).parent / "static"
FRONTEND = Path(settings.frontend_dist) if settings.frontend_dist else Path(__file__).resolve().parents[2] / "frontend" / "dist"


# ---------------- models ----------------
class UrlIn(BaseModel):
    url: str
    collection: str | None = None


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    collection: str | None = None
    history: list[ChatMessage] = []
    doc_ids: list[str] | None = None
    stream: bool = True


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    collection: str | None = None
    doc_ids: list[str] | None = None


class CollectionIn(BaseModel):
    name: str
    title: str = ""
    allowed_origins: list[str] = []
    brand: dict = {}


class CollectionPatch(BaseModel):
    title: str | None = None
    allowed_origins: list[str] | None = None
    brand: dict | None = None


# ---------------- startup ----------------


# ---------------- health / config ----------------
@app.get("/api/health", tags=["system"])
def health():
    st = llm.status()
    return {
        "status": "ok",
        "version": __version__,
        "dev_mode": not settings.admin_api_key,
        "llm": st,
        "embeddings": {"text": settings.text_embed_model, "image": settings.image_embed_model,
                       "reranker": settings.reranker_model or None},
        "items": get_store().count(),
    }


@app.get("/api/config", tags=["system"])
def public_config(collection: str | None = None, p: Principal = Depends(get_principal)):
    """Branding and UI settings for a collection (used by the widget and the web UI)."""
    name = p.resolve_collection(collection)
    c = get_collections().get(name)
    return {"collection": name, "title": c["title"], "brand": c["brand"], "admin": p.is_admin}


# ---------------- collections ----------------
@app.get("/api/collections", tags=["collections"])
def list_collections(_: Principal = Depends(require_admin)):
    store = get_store()
    out = []
    for c in get_collections().list():
        out.append({**c, "documents": len(store.list_documents(c["name"]))})
    return out


@app.post("/api/collections", tags=["collections"], status_code=201)
def create_collection(body: CollectionIn, _: Principal = Depends(require_admin)):
    try:
        return get_collections().create(body.name, body.title, body.allowed_origins, body.brand)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.patch("/api/collections/{name}", tags=["collections"])
def update_collection(name: str, body: CollectionPatch, _: Principal = Depends(require_admin)):
    if not get_collections().get(name):
        raise HTTPException(404, "Collection not found")
    return get_collections().update(name, body.title, body.allowed_origins, body.brand)


@app.post("/api/collections/{name}/rotate-key", tags=["collections"])
def rotate_key(name: str, _: Principal = Depends(require_admin)):
    if not get_collections().get(name):
        raise HTTPException(404, "Collection not found")
    return get_collections().rotate_key(name)


@app.delete("/api/collections/{name}", tags=["collections"])
def delete_collection(name: str, _: Principal = Depends(require_admin)):
    if not get_collections().get(name):
        raise HTTPException(404, "Collection not found")
    try:
        get_collections().delete(name)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    removed = get_store().delete_collection_docs(name)
    return {"deleted": name, "documents_removed": removed}


# ---------------- ingestion ----------------
@app.post("/api/ingest/files", tags=["ingestion"], status_code=202)
async def ingest_files(
    files: list[UploadFile] = File(...),
    collection: str | None = Form(None),
    p: Principal = Depends(require_admin),
):
    col = p.resolve_collection(collection)
    jobs = []
    max_bytes = settings.max_upload_mb * 1024 * 1024
    for f in files:
        name = Path(f.filename or "upload").name
        if Path(name).suffix.lower() not in SUPPORTED:
            jobs.append({"source": name, "status": "error", "error": "Unsupported file type"})
            continue
        tmp = Path(tempfile.mkstemp(suffix=Path(name).suffix)[1])
        size = 0
        with tmp.open("wb") as out:
            while chunk := await f.read(1024 * 1024):
                size += len(chunk)
                if size > max_bytes:
                    break
                out.write(chunk)
        if size > max_bytes:
            tmp.unlink(missing_ok=True)
            jobs.append({"source": name, "status": "error", "error": f"File larger than {settings.max_upload_mb} MB"})
            continue
        job = get_ingestor().submit_file(tmp, name, col)
        jobs.append({"job_id": job.id, "source": name, "status": job.status})
    return {"jobs": jobs}


@app.post("/api/ingest/url", tags=["ingestion"], status_code=202)
def ingest_url(body: UrlIn, p: Principal = Depends(require_admin)):
    from .ingest.web import UnsafeURL, check_url

    col = p.resolve_collection(body.collection)
    try:
        url = check_url(body.url)
    except UnsafeURL as e:
        raise HTTPException(400, str(e)) from e
    job = get_ingestor().submit_url(url, col)
    return {"job_id": job.id, "source": url, "status": job.status}


@app.get("/api/jobs", tags=["ingestion"])
def list_jobs(collection: str | None = None, _: Principal = Depends(require_admin)):
    return get_ingestor().list(collection)


@app.get("/api/jobs/{job_id}", tags=["ingestion"])
def get_job(job_id: str, _: Principal = Depends(require_admin)):
    from dataclasses import asdict

    job = get_ingestor().get(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return asdict(job)


# ---------------- documents ----------------
@app.get("/api/documents", tags=["documents"])
def list_documents(collection: str | None = None, p: Principal = Depends(require_admin)):
    return get_store().list_documents(p.resolve_collection(collection))


@app.delete("/api/documents/{doc_id}", tags=["documents"])
def delete_document(doc_id: str, _: Principal = Depends(require_admin)):
    if not get_store().delete_document(doc_id):
        raise HTTPException(404, "Document not found")
    return {"deleted": doc_id}


@app.get("/api/documents/{doc_id}/items", tags=["documents"])
def document_items(doc_id: str, kind: str | None = Query(None, pattern="^(text|table|image|link)$"),
                   _: Principal = Depends(require_admin)):
    from .retrieval import to_source

    if not get_store().get_document(doc_id):
        raise HTTPException(404, "Document not found")
    rows = get_store().items_for_doc(doc_id, kind)
    rows.sort(key=lambda r: (r.get("page") or 0, r["kind"]))
    return [to_source(r, i + 1) for i, r in enumerate(rows)]


_PAGE_RE = re.compile(r"^[A-Za-z0-9]{1,64}$")


@app.get("/api/documents/{doc_id}/pages/{page}.jpg", tags=["documents"], response_class=FileResponse)
def page_image(doc_id: str, page: int):
    """Rendered page preview for citations (cached on disk)."""
    from .ingest.pdf import render_page

    if not _PAGE_RE.match(doc_id) or page < 1:
        raise HTTPException(404)
    doc = get_store().get_document(doc_id)
    if not doc or doc["source_type"] != "pdf":
        raise HTTPException(404)
    out = settings.assets_dir / doc_id / "pages" / f"{page}.jpg"
    if not out.exists():
        src = next(iter(settings.uploads_dir.glob(f"{doc_id}.*")), None)
        if not src:
            raise HTTPException(404)
        try:
            render_page(src, page, out, settings.page_render_dpi)
        except ValueError as e:
            raise HTTPException(404, str(e)) from e
    return FileResponse(out, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


# ---------------- search & chat ----------------
@app.post("/api/search", tags=["chat"])
def search(body: SearchIn, p: Principal = Depends(get_principal)):
    return {"sources": retrieve(body.query, p.resolve_collection(body.collection), body.doc_ids)}


def _sse(events):
    for ev in events:
        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"


@app.post("/api/chat", tags=["chat"])
async def chat(body: ChatIn, p: Principal = Depends(get_principal)):
    """Ask a question. With `stream=true` (default) returns Server-Sent Events:
    `sources` (all retrieved items), many `token` events, then `done` with the cited numbers.
    With `stream=false` returns one JSON object."""
    col = p.resolve_collection(body.collection)
    history = [m.model_dump() for m in body.history]
    events = answer_stream(body.question, col, history, body.doc_ids)
    if body.stream:
        return StreamingResponse(
            iterate_in_threadpool(_sse(events)),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    def collect():
        out = {"answer": "", "sources": [], "cited": [], "error": None}
        for ev in events:
            if ev["type"] == "sources":
                out["sources"] = ev["sources"]
            elif ev["type"] == "token":
                out["answer"] += ev["text"]
            elif ev["type"] == "done":
                out["cited"] = ev["cited"]
            elif ev["type"] == "error":
                out["error"] = ev["message"]
        return out

    return JSONResponse(await run_in_threadpool(collect))


# ---------------- static: assets, widget, web UI ----------------
app.mount("/assets", StaticFiles(directory=settings.assets_dir), name="assets")


@app.get("/widget.js", include_in_schema=False)
def widget_js():
    return FileResponse(STATIC / "widget.js", media_type="application/javascript; charset=utf-8",
                        headers={"Cache-Control": "public, max-age=300"})


if FRONTEND.exists():
    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = (FRONTEND / path).resolve()
        if path and f.is_file() and FRONTEND.resolve() in f.parents:
            return FileResponse(f)
        return FileResponse(FRONTEND / "index.html")
else:

    @app.get("/", include_in_schema=False)
    def root():
        return {"message": "API is running. Build the web UI (frontend/) or open /docs for the API."}
