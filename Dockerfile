# ---------- 1) build the web UI ----------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- 2) runtime (CPU only, ~600 MB image) ----------
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    FRONTEND_DIST=/app/frontend/dist \
    HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/ ./
COPY --from=web /web/dist /app/frontend/dist

# Optional: bake the embedding models into the image so containers start offline.
#   docker build --build-arg PRELOAD_MODELS=true .
ARG PRELOAD_MODELS=false
RUN if [ "$PRELOAD_MODELS" = "true" ]; then \
      DATA_DIR=/opt/preload python -c "from app.embeddings import get_embedder; get_embedder()" && \
      mkdir -p /data && cp -r /opt/preload/models /data/models && rm -rf /opt/preload; \
    fi

RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown -R app /data
USER app
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:%s/api/health' % __import__('os').environ.get('PORT','8000'), timeout=4).status == 200 else 1)"
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
