# Architecture

## Design goals

1. **Anyone can run it:** CPU-only, 8 GB of RAM, no paid services, one process plus an LLM.
2. **Answers show evidence:** retrieve and display tables, charts, images and links, not only text.
3. **Drop-in for companies:** API keys, per-site collections, CORS, a widget, and a pluggable LLM.

## Components

| Layer | Choice | Why |
|---|---|---|
| API | FastAPI (`backend/app/main.py`) | Async streaming (SSE), automatic OpenAPI docs |
| PDF parsing | PyMuPDF (`ingest/pdf.py`) | Fast on CPU. Extracts text blocks, tables (`find_tables`), embedded images, **vector drawings** (`cluster_drawings`, which is how most charts in generated PDFs are stored) and hyperlinks, all with page coordinates |
| Web parsing | trafilatura + BeautifulSoup (`ingest/web.py`) | Main-content extraction, plus images with captions and alt text, `<table>`s and outbound links from the content area (nav and footer are dropped). SSRF-guarded |
| Text embeddings | `nomic-embed-text-v1.5` (quantized ONNX, ~130 MB) | Strong retrieval quality for its size, 8k context |
| Image embeddings | `nomic-embed-vision-v1.5` (quantized ONNX, ~100 MB) | **Shares the text model's vector space**, so a plain text query finds images directly |
| Reranker | `ms-marco-MiniLM-L-6-v2` (ONNX, ~80 MB) | Cross-encoder precision for little CPU cost |
| Vector DB | LanceDB, embedded (`store.py`) | No server; vectors, BM25 full-text index and metadata in local files |
| LLM | Ollama (Gemma 4 E2B or E4B by default) or any OpenAI-compatible API (`llm.py`) | Free and private by default; companies can point it at their own GPU servers or hosted models |
| UI | React + Vite (`frontend/`) | Simple chat interface, inline media, dark and light mode |
| Widget | Plain JS + Shadow DOM (`backend/app/static/widget.js`) | No build step, no CSS conflicts, about 12 KB |

## Ingestion pipeline (`ingest/pipeline.py`)

1. **Parse** the file or URL into `Item`s. Each has a `kind` (`text` | `table` | `image` | `link`), searchable `text`, a page, and `content` (table HTML or the URL) or an `asset` (a PNG crop).
   - Figure and table items carry their **caption** (`Figure 3: …` / `Table 2: …`, found by proximity), nearby context and, for charts, the text inside the chart region (axis labels, legend, values).
2. **Optional captioning** (`CAPTION_IMAGES=true`): the vision LLM writes a short description of each figure (chart type, axes, trend), which is added to its searchable text.
3. **Embed**: every item's text with the text model, and every figure's pixels with the vision model.
4. **Index** into one LanceDB table with columns `vector`, `img_vector` and `text` (BM25), filterable by `collection`, `doc_id` and `kind`.

Re-ingesting the same file name or URL in a collection replaces the old version.

## Retrieval (`retrieval.py`)

```
query ─► text vector ─┬─► dense search over all items  ┐
                      │                                ├─ reciprocal rank fusion ─► cross-encoder rerank
query ─► BM25 ────────┴─► keyword search               ┘
query text vector ──────► image-vector search (figures)  ─► visual similarity
```

Selection applies quotas per type so evidence of every kind can appear:

- **text**: the best chunk always, plus others above `MIN_RERANK_SCORE`
- **tables and images**: kept above `MEDIA_MIN_RERANK`. Images are also kept when the picture itself matches (`VISUAL_MIN_SIM`)
- **intent boost**: if the question says "table", "chart", "link" and so on, the best item of that type is kept under a looser threshold
- **links**: above `MIN_RERANK_SCORE`

## Generation (`rag.py`)

Sources are numbered `[1]…[n]` with their type, document and page. Tables are passed as Markdown, links with their URL, and figures with caption and context. Up to `MAX_IMAGES_TO_LLM` top images are attached as real images when the model has vision. The model is told to cite every claim. Unknown citation numbers are dropped from the `done` event. The UI and the widget render cited media inline.

## Multi-tenancy and security (`security.py`, `collections_registry.py`)

- Collections isolate data. Every search is filtered by `collection` inside LanceDB.
- Admin key versus per-collection public keys (`pk_…`), with an origin allow-list per collection, a token-bucket rate limit per visitor, and dynamic CORS built from the collections' origins.
- Identifiers interpolated into filters are validated against `[A-Za-z0-9_-]`.
- URL ingestion resolves DNS and refuses private, loopback and link-local addresses, including after redirects.

## Scaling notes

- One app process per data volume. Concurrency comes from threads, and ingestion runs in a bounded thread pool (`INGEST_WORKERS`).
- The LLM is the bottleneck. Scale it independently with Ollama on a GPU, or vLLM or a hosted API through `LLM_PROVIDER=openai`.
- For very large corpora (millions of items), add a LanceDB vector index (IVF-PQ) on `vector` and `img_vector`. Search code doesn't change.

## Roadmap

- **Visual page retrieval:** ColModernVBERT (250M, MIT, CPU-friendly) multi-vector page embeddings for scanned PDFs and complex layouts
- **Docling** (optional) for DOCX, PPTX and higher-accuracy tables
- **Clipstral** (optional) as the image and video embedder for photo-heavy collections
- **Graph mode** (optional, GPU): entity and relationship index for multi-document questions
