# Multimodal RAG

**Ask questions about your PDFs, web pages and images, and get answers that show the actual tables, charts, images and links, each with a citation.**

Lightweight, free and self-hosted. It runs on an ordinary laptop with no GPU and no paid API keys, and drops into any website with one script tag.

Built by **KTK**.

![Chat answer with a chart and a table](docs/images/chat-light.png)

<sub>Screenshots use a small sample report; the answer text is illustrative.</sub>

## Highlights

- **Multimodal retrieval:** returns text passages, **tables** (as real tables), **charts and diagrams** (including vector charts drawn inside PDFs), **images** and **links**, not just text.
- **Grounded answers:** streamed answers with numbered citations. Click a citation to see the figure, the table or the original page.
- **Runs anywhere:** CPU-only. The embedding models total about 230 MB, the database is embedded (LanceDB), and the local LLM runs through Ollama (Gemma 4 E2B or E4B by default).
- **Bring any LLM:** local Ollama by default, or any OpenAI-compatible API (Gemini or Groq free tiers, vLLM, LM Studio and others) with one setting.
- **Company-ready:** one-line embeddable chat widget, a REST and streaming API with OpenAPI docs, API keys, per-site collections, CORS, rate limits and branding.
- **Deploy-ready:** Docker image, Docker Compose (CPU and GPU), health checks, CI, Kubernetes manifests and a free public URL option.

## Quick start

**Windows (no Docker):** install [Python 3.10–3.13](https://www.python.org/downloads/), [Node.js 22.12+](https://nodejs.org) and [Ollama](https://ollama.com/download), then right-click `start.ps1` and choose Run with PowerShell (or run `powershell -ExecutionPolicy Bypass -File .\start.ps1`). It opens http://localhost:8000.

**Any OS with Docker:**

```bash
cp .env.example .env        # optional: edit settings
docker compose up -d        # first run downloads the model (a few GB)
# open http://localhost:8000
```

**New to this?** Follow the step-by-step [Getting started on Windows](docs/GETTING_STARTED_WINDOWS.md) guide.

## How it works

```
PDF / web page / image
   │  PyMuPDF · trafilatura
   ▼
text chunks · tables (HTML) · images & vector charts (PNG crops) · links (anchor + URL)
   │  nomic-embed-text + nomic-embed-vision (one shared vector space, ONNX on CPU)
   ▼
LanceDB (embedded): vectors + BM25 keyword index + metadata
   │
question ──► dense + keyword search ──► rank fusion ──► cross-encoder rerank
            + text-to-image visual search             ──► per-type quotas (text/table/image/link)
   │
   ▼
LLM (Ollama or OpenAI-compatible) gets the numbered sources (+ top images if it has vision)
   │
   ▼
streamed answer with [n] citations ──► UI / widget shows the cited tables, charts, images and links
```

More detail is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Hardware

| Setup | RAM | Notes |
|---|---|---|
| Local, `gemma4:e2b` | 8 GB | Works on most laptops; on CPU, answers stream more slowly than on a GPU |
| Local, `gemma4:e4b` | 16 GB | Better answers (recommended) |
| Local with an NVIDIA GPU | 8 GB+ VRAM | Much faster; use `docker-compose.gpu.yml` |
| API mode (Gemini or Groq free tier) | 2 GB | No model download, only about 1 GB of disk |

Disk: about 1 GB for the app and embedding models, plus 2–4 GB for a local LLM, plus your documents.

## Embed on any website

```html
<script src="https://YOUR-SERVER/widget.js" data-key="pk_your_public_key" defer></script>
```

![Widget on a website](docs/images/widget.png)

See [docs/EMBED_WIDGET.md](docs/EMBED_WIDGET.md) for keys, allowed origins and branding.

## Documentation

- [Getting started on Windows](docs/GETTING_STARTED_WINDOWS.md): install, run, upload, ask
- [Deployment](docs/DEPLOYMENT.md): Docker, free public URL, cloud VM, Kubernetes, HTTPS, backups
- [API](docs/API.md): REST and streaming endpoints (live docs at `/docs`)
- [Embeddable widget](docs/EMBED_WIDGET.md)
- [Configuration](.env.example): every setting with comments
- [Architecture](docs/ARCHITECTURE.md)

## Development

```bash
# backend
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
EMBED_BACKEND=hash pytest -q          # fast offline tests
uvicorn app.main:app --reload         # http://localhost:8000

# frontend (hot reload, proxies /api to :8000)
cd frontend && npm install && npm run dev   # http://localhost:5173
```

## Roadmap

- Visual page retrieval with ColModernVBERT (finds charts and scanned pages by appearance)
- Optional figure captioning presets and OCR for scanned PDFs
- Optional add-ons: Docling parser for DOCX/PPTX, Clipstral image and video embeddings, and a graph mode

## License

[MIT](LICENSE) © 2026 KTK
