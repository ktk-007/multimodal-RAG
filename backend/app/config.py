"""Runtime configuration. Every value can be overridden with an environment
variable of the same name (case-insensitive) or in a `.env` file."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Storage
    data_dir: Path = Path("./data")
    frontend_dist: str = ""  # path to the built web UI; defaults to ../frontend/dist

    # Security / multi-site
    admin_api_key: str = ""  # empty = open "dev mode" (fine on localhost, never in production)
    cors_origins: str = "*"  # comma-separated list for the admin UI/API; widgets use per-collection origins
    public_rate_limit_per_min: int = 30  # per visitor IP, for widget/public keys
    app_name: str = "Multimodal RAG"
    brand_color: str = "#4f46e5"

    # LLM provider: "ollama" (free, local, default) or "openai" (any OpenAI-compatible
    # server: vLLM, LM Studio, llama.cpp server, TGI, or a hosted API)
    llm_provider: str = "ollama"
    openai_base_url: str = "http://localhost:8000/v1"
    openai_api_key: str = ""

    # Local LLM (Ollama). Any vision-capable model works; text-only models work too
    # (images are then described from their captions only).
    ollama_url: str = "http://localhost:11434"
    llm_model: str = "gemma4:e2b"
    llm_temperature: float = 0.2
    llm_num_ctx: int = 8192
    llm_timeout_s: float = 600.0
    send_images_to_llm: bool = True  # pass top retrieved images to a vision model
    max_images_to_llm: int = 2

    # Embeddings (ONNX via fastembed, CPU friendly). The text and vision models
    # share one embedding space, so a text query can find images directly.
    embed_backend: str = "fastembed"  # "fastembed" | "hash" (tests / offline demo)
    text_embed_model: str = "nomic-ai/nomic-embed-text-v1.5-Q"
    image_embed_model: str = "nomic-ai/nomic-embed-vision-v1.5-Q"
    text_query_prefix: str = "search_query: "
    text_doc_prefix: str = "search_document: "
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"  # "" disables reranking
    embed_max_tokens: int = 512  # caps memory on CPU; chunks are ~300 tokens
    embed_threads: int = 0  # CPU threads for embedding/reranking (0 = all cores); lower it to keep a laptop responsive

    # Ingestion
    chunk_chars: int = 1200
    chunk_overlap: int = 200
    min_image_px: int = 120  # ignore icons / decorations smaller than this
    max_images_per_doc: int = 200
    page_render_dpi: int = 110
    caption_images: bool = False  # ask the LLM to describe each figure at ingest (slow on CPU)
    max_upload_mb: int = 100
    ingest_workers: int = 1
    web_timeout_s: float = 30.0
    allow_private_urls: bool = False  # allow ingesting intranet/localhost URLs

    # Retrieval
    top_k_text: int = 6
    top_k_images: int = 4
    top_k_tables: int = 3
    top_k_links: int = 5
    candidate_pool: int = 30
    min_rerank_score: float = -4.0  # extra text/tables/links/images below this reranker score are dropped
    media_min_rerank: float = -7.5  # tables/images: looser threshold (captions are short, tables are markdown)
    intent_min_rerank: float = -10.0  # when the query asks for a table/chart/link, keep the best one above this
    visual_min_sim: float = 0.06  # image kept on looks alone if query-image cosine >= this (nomic scale)

    # Hallucination guards (see eval/RESULTS.md for their measured effect)
    strict_grounding: bool = False  # stricter system prompt: no outside knowledge, fixed "not found" reply
    min_answer_rerank: float = -100.0  # if no retrieved source scores above this, decline without calling the LLM

    @property
    def db_dir(self) -> Path:
        return self.data_dir / "lancedb"

    @property
    def assets_dir(self) -> Path:
        return self.data_dir / "assets"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    for d in (s.data_dir, s.db_dir, s.assets_dir, s.uploads_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
