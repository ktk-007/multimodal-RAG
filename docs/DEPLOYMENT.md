# Deployment

The app is one container (API, web UI and widget) plus an LLM, which is either a local Ollama container or any OpenAI-compatible API. All data lives in one volume (`/data`): the LanceDB index, extracted figures, uploaded originals and the downloaded embedding models.

## Before you expose it: checklist

- [ ] Set `ADMIN_API_KEY` to a long random value (`openssl rand -hex 24`). Without it the API is open (dev mode).
- [ ] Set `CORS_ORIGINS` to the domains of your own admin tools. Don't use `*`.
- [ ] For each website that embeds the widget, set the collection's `allowed_origins`. See [EMBED_WIDGET.md](EMBED_WIDGET.md).
- [ ] Put it behind HTTPS. A tunnel, Caddy or an ingress all work. The widget must be loaded over HTTPS on HTTPS sites.
- [ ] Back up the `/data` volume.
- [ ] Keep `ALLOW_PRIVATE_URLS=false` so users can't make the server fetch internal URLs.

## 1. Single machine with Docker Compose (any OS, any cloud VM)

```bash
git clone https://github.com/ktk-007/multimodal-RAG.git && cd multimodal-RAG
cp .env.example .env    # set ADMIN_API_KEY, LLM_MODEL, …
docker compose up -d
docker compose logs -f app
```

| Variant | Command |
|---|---|
| CPU (default) | `docker compose up -d` |
| NVIDIA GPU | `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d` |
| Hosted or OpenAI-compatible LLM (no Ollama) | set `LLM_PROVIDER=openai` and the related settings in `.env`, then `docker compose up -d --no-deps app` |
| Embedding models baked into the image (offline start) | `docker build --build-arg PRELOAD_MODELS=true -t multimodal-rag .` |

Health check: `GET /api/health` returns `status`, LLM reachability and the item count. The container has a Docker `HEALTHCHECK`.

## 2. Free public URL (no domain, no port forwarding)

The compose file includes a **Cloudflare quick tunnel**. It is free and needs no account:

```bash
docker compose --profile tunnel up -d
docker compose logs tunnel | grep trycloudflare.com
```

Open the `https://….trycloudflare.com` URL it prints. It changes on every restart. For a permanent URL on your own domain, create a free named tunnel in the Cloudflare dashboard (Zero Trust, then Networks, then Tunnels) and point it at `http://app:8000`.

This is the realistic free setup. Your PC or a home server runs the models, and the tunnel makes it reachable. The same approach works without Docker: install `cloudflared` and run `cloudflared tunnel --url http://localhost:8000`.

## 3. Cloud VM

Any provider works (AWS, GCP, Azure, Hetzner, DigitalOcean, Oracle Cloud). Use 2 or more vCPUs, 8–16 GB of RAM and 40 GB of disk for local models. API mode needs much less, about 1–2 GB of RAM.

```bash
# Ubuntu
curl -fsSL https://get.docker.com | sh
git clone https://github.com/ktk-007/multimodal-RAG.git && cd multimodal-RAG
cp .env.example .env && nano .env
docker compose up -d
```

HTTPS with Caddy (automatic Let's Encrypt). Run it next to the stack:

```bash
docker run -d --name caddy --network multimodal-rag_default -p 80:80 -p 443:443 \
  -v caddy:/data caddy:2 caddy reverse-proxy --from rag.your-domain.com --to app:8000
```

## 4. Kubernetes

```bash
kubectl create namespace rag
kubectl -n rag create secret generic rag-secrets --from-literal=ADMIN_API_KEY=$(openssl rand -hex 24)
kubectl -n rag apply -f deploy/k8s/multimodal-rag.yaml
```

Edit the ConfigMap, the Ingress host and the image tag first. Notes:

- Run **one replica** of the app per data volume. The index is embedded (LanceDB on a ReadWriteOnce volume). Scale vertically, or run separate deployments per tenant group.
- Ollama can be scheduled on a GPU node pool. Uncomment `nvidia.com/gpu`. Or point `LLM_PROVIDER=openai` at an existing vLLM or TGI service.
- Streaming needs proxy buffering off. The example ingress sets this for nginx.

## 5. Container image

CI builds the image on every push. Tag a release to publish it to GitHub Container Registry, which is free:

```bash
git tag v1.0.0 && git push origin v1.0.0
# -> ghcr.io/ktk-007/multimodal-rag:1.0.0 and :latest (amd64 + arm64)
```

## Reverse proxy notes

- Disable response buffering for `/api/chat` (SSE). For example, nginx: `proxy_buffering off;`. The app also sends `X-Accel-Buffering: no`.
- Raise the upload limit to match `MAX_UPLOAD_MB` (nginx: `client_max_body_size 100m;`).
- Raise the read timeout to about 600 s for slow CPU answers.

## Backups and upgrades

```bash
# backup
docker run --rm -v multimodal-rag_rag-data:/data -v "$PWD":/backup alpine tar czf /backup/rag-data.tgz -C /data .
# upgrade
git pull && docker compose build app && docker compose up -d
```

If you change `TEXT_EMBED_MODEL` or `IMAGE_EMBED_MODEL`, the index is rebuilt empty, so re-ingest your documents.

## Sizing guide

| Load | Suggestion |
|---|---|
| Personal or team, under 20 users | Laptop or small VM, `gemma4:e2b`/`e4b` on CPU |
| Company site widget, moderate traffic | VM with one GPU (Ollama) or a hosted API, `INGEST_WORKERS=2` (keep one app process: requests already run concurrently in threads) |
| High traffic | Hosted LLM or a vLLM cluster through `LLM_PROVIDER=openai`, app on a 4–8 vCPU node |
