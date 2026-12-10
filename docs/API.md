# API

Interactive docs (Swagger) are at **`/docs`**, and the OpenAPI schema is at `/openapi.json`. You can generate a client in any language from it.

## Authentication

Send `X-API-Key: <key>` (or `Authorization: Bearer <key>`).

| Key | Can do |
|---|---|
| Admin key (`ADMIN_API_KEY`) | Everything: collections, ingestion, documents, chat and search in any collection |
| Collection public key (`pk_…`) | Chat, search and config for **its own collection** only, from allowed origins, rate limited |
| No `ADMIN_API_KEY` set | Dev mode: everything is open. Use on localhost only. |

Requests without a `collection` field use `default`.

## Endpoints

| Method and path | Auth | Purpose |
|---|---|---|
| `GET /api/health` | none | Status, LLM reachability, item count |
| `GET /api/config` | any | Branding for the caller's collection |
| `GET /api/collections` | admin | List collections with document counts |
| `POST /api/collections` | admin | Create `{name, title, allowed_origins, brand}` |
| `PATCH /api/collections/{name}` | admin | Update title, origins or brand |
| `POST /api/collections/{name}/rotate-key` | admin | New public key |
| `DELETE /api/collections/{name}` | admin | Delete a collection and its documents |
| `POST /api/ingest/files` | admin | Multipart `files` (repeatable) and optional `collection` → job ids |
| `POST /api/ingest/url` | admin | `{url, collection}` → job id |
| `GET /api/jobs`, `GET /api/jobs/{id}` | admin | Ingestion progress (`queued`, `running`, `done`, `error`) |
| `GET /api/documents?collection=` | admin | List documents with counts per type |
| `GET /api/documents/{id}/items?kind=` | admin | Everything extracted from a document |
| `DELETE /api/documents/{id}` | admin | Remove a document, its vectors and its files |
| `GET /api/documents/{id}/pages/{n}.jpg` | none* | Rendered PDF page, used for citation previews |
| `POST /api/search` | any | `{query, collection?, doc_ids?}` → ranked multimodal sources |
| `POST /api/chat` | any | `{question, history?, collection?, doc_ids?, stream?}` |
| `GET /assets/...` | none* | Extracted figures and table crops |
| `GET /widget.js` | none | Embeddable widget |

\* Document and asset ids are random 64-bit identifiers that are only revealed through authorised responses.

## Chat streaming

`POST /api/chat` with `"stream": true` (the default) returns `text/event-stream`:

```
data: {"type":"sources","sources":[ {...}, {...} ]}
data: {"type":"token","text":"Revenue grew "}
data: {"type":"token","text":"24% [1]."}
data: {"type":"done","cited":[1]}
```

An `{"type":"error","message":"..."}` event is sent if the LLM fails. The sources are still delivered.

With `"stream": false`, you get one JSON object: `{answer, sources, cited, error}`.

### Source object

```json
{
  "n": 3,
  "id": "a1b2c3d4e5f60718",
  "kind": "table",
  "doc_id": "0f1e2d3c4b5a6978",
  "doc_title": "Annual Report 2025",
  "source": "annual_report.pdf",
  "source_type": "pdf",
  "page": 4,
  "text": "Table 1: Revenue by region\n| Region | Revenue | ...",
  "content": "<table>...</table>",
  "asset_url": "/assets/0f1e2d3c4b5a6978/table-p4-a1b2.png",
  "page_url": "/api/documents/0f1e2d3c4b5a6978/pages/4.jpg",
  "meta": {"caption": "Table 1: Revenue by region"},
  "score": 2.49
}
```

`kind` is `text`, `table` (with `content` holding HTML), `image` (charts, photos and diagrams, with `asset_url`) or `link` (with `content` holding the URL and `meta.anchor` the link text). Cells in table HTML are escaped by the server.

### Examples

```bash
curl -N -X POST http://localhost:8000/api/chat -H "Content-Type: application/json" \
  -H "X-API-Key: $KEY" -d '{"question":"Show the revenue chart"}'
```

```python
import httpx, json
with httpx.stream("POST", "http://localhost:8000/api/chat", headers={"X-API-Key": KEY},
                  json={"question": "What tables mention pricing?"}, timeout=600) as r:
    for line in r.iter_lines():
        if line.startswith("data:"):
            ev = json.loads(line[5:])
            if ev["type"] == "token":
                print(ev["text"], end="", flush=True)
```
