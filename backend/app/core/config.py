from typing import Annotated, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ENV: Literal["development", "production"] = "development"

    MONGODB_URI: str = "mongodb://mongodb:27017"
    # MongoDB with mongot (mongodb-atlas-local, Atlas): create the full-text search index.
    MONGOT_ENABLED: bool = False
    # How chunks are found: "dense" (Pinecone only) or "hybrid" (dense plus mongot BM25, fused
    # with reciprocal rank fusion; needs MONGOT_ENABLED). Candidates are taken from each side.
    RETRIEVAL_MODE: Literal["dense", "hybrid"] = "dense"
    RETRIEVAL_CANDIDATES: int = 40
    # Cross-encoder reranking of the first RERANK_CANDIDATES chunks (eval/results/lab/
    # step4-rerank.json); an empty model name turns it off.
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    RERANK_CANDIDATES: int = 20
    # What the prompt holds: this many chunks, each widened by NEIGHBOUR_RADIUS chunks on both
    # sides (0 = the chunks alone).
    CONTEXT_CHUNKS: int = 5
    NEIGHBOUR_RADIUS: int = 0
    # How a follow-up question becomes a search query (app/rag/condense.py).
    CONDENSE_STRATEGY: Literal["llm", "llm_full", "concat", "none"] = "llm"
    DATABASE_NAME: str = "docintelli"
    REDIS_URL: str = "redis://localhost:6379/0"

    # Who answers questions. Local by default: Ollama's OpenAI-compatible API on the host.
    # LLM_PROVIDER=gemini uses the Gemini API (GEMINI_API_KEY), e.g. for the public demo.
    LLM_PROVIDER: Literal["openai_compatible", "gemini"] = "openai_compatible"
    LLM_BASE_URL: str = "http://localhost:11434/v1"
    LLM_API_KEY: str = ""
    LLM_MODEL: str = "llama3.1:8b"
    LLM_TIMEOUT_S: float = 60
    # A second model of the same provider, used when LLM_MODEL is busy, fails, answers nothing or
    # has not started within LLM_FIRST_TOKEN_TIMEOUT_S (D38). Empty = no backup.
    LLM_FALLBACK_MODEL: str = ""
    LLM_FIRST_TOKEN_TIMEOUT_S: float = 15
    GEMINI_API_KEY: str = ""
    PINECONE_API_KEY: str = ""
    # One index per environment and embedder: "{prefix}-{embedder slug}", created on first upsert.
    PINECONE_INDEX_PREFIX: str = "docintelli-dev"
    PINECONE_CLOUD: str = "aws"
    PINECONE_REGION: str = "us-east-1"
    EMBEDDER_MODEL: str = "sentence-transformers/all-MiniLM-L6-v2"
    # Device for in-process models: empty = automatic (cuda, mps or cpu); the eval lab uses cpu.
    MODELS_DEVICE: str = ""
    # Load the in-process models at start-up (the API's embedder and reranker, the worker's
    # embedder), so the first request doesn't wait for them and a healthy API has them loaded.
    WARM_UP_MODELS: bool = True
    # Chunking (phase 4, eval/results/lab/step1-chunking.json): token budget per chunk (capped by
    # the embedder's limit), overlap between packed chunks, and whether the heading path is
    # prepended to the text that gets embedded. The sweep found no consistent benefit from
    # embedding headings or from overlap, so both are off; the heading path is still stored.
    CHUNK_TOKENS: int = 256
    CHUNK_OVERLAP_TOKENS: int = 0
    EMBED_HEADINGS: bool = False

    CLERK_ISSUER_URL: str = ""
    # Origins allowed in the token's `azp` claim (comma-separated in the environment).
    CLERK_AUTHORIZED_PARTIES: Annotated[list[str], NoDecode] = []
    CLERK_WEBHOOK_SECRET: str = ""
    # Clerk Backend API key (sk_...): lets the server check that the owner of an organization
    # access token is still a member. Without it only personal tokens can be created.
    CLERK_SECRET_KEY: str = ""

    # Browser origins allowed by CORS (comma-separated). Empty in development means
    # the local Vite dev server.
    CORS_ORIGINS: Annotated[list[str], NoDecode] = []

    # Shared between the api and the worker (a named volume in docker-compose).
    UPLOAD_DIR: str = "/data/uploads"
    MAX_UPLOAD_MB: int = 25
    # Pages the worker fetches itself: byte cap and per-request timeout.
    FETCH_MAX_MB: int = 10
    FETCH_TIMEOUT_S: float = 20
    # Pre-downloaded docling models (the Docker image bakes them in); empty = docling's cache.
    DOCLING_ARTIFACTS_PATH: str = ""
    # Ingestion retries (Celery) and the reconciler's limits.
    INGEST_MAX_ATTEMPTS: int = 3
    INGEST_STUCK_MINUTES: int = 30
    # Waiting in the queue isn't being stuck: a `queued` document is re-enqueued only after
    # this long (its message was probably lost, e.g. the enqueue failed).
    INGEST_QUEUED_STUCK_HOURS: int = 6
    # Hard limit per ingestion task; the soft limit is 60 s earlier. Raise it for very large
    # PDFs on slow machines or links (the eval stack uses 3600).
    INGEST_TIME_LIMIT_S: int = 900
    MAX_PROJECTS_PER_USER: int = 20
    MAX_DOCUMENTS_PER_PROJECT: int = 500

    # Chat threads (phase 5): messages replayed to the model as history, and threads per project.
    HISTORY_MESSAGES: int = 10
    MAX_THREADS_PER_PROJECT: int = 200
    # Query traces expire after this many days (a TTL index on `query_traces.created_at`).
    TRACE_TTL_DAYS: int = 30

    # Sources (sitemaps, Git repositories): per project, and pages/files per source.
    MAX_SOURCES_PER_PROJECT: int = 20
    SOURCE_MAX_DOCUMENTS: int = 200
    # Pasted or uploaded text documents.
    MAX_TEXT_UPLOAD_MB: int = 5
    # How often the scheduler looks for sources due for a re-sync.
    SYNC_DUE_INTERVAL_S: int = 900
    # Crawling: pause between page requests, and the largest robots.txt Crawl-delay honoured.
    CRAWL_DELAY_S: float = 1.0
    CRAWL_MAX_DELAY_S: float = 10.0
    # Sitemaps: files followed per source, and the decompressed size cap of each.
    SITEMAP_MAX_FILES: int = 50
    SITEMAP_MAX_MB: int = 50
    # Git sources: allowed hosts (comma-separated in the environment), archive download cap,
    # per-file size cap, and the most archive members read.
    GIT_HOSTS: Annotated[list[str], NoDecode] = ["github.com", "gitlab.com"]
    GIT_ARCHIVE_MAX_MB: int = 50
    GIT_MAX_FILE_KB: int = 1024
    GIT_MAX_MEMBERS: int = 50000

    # The MCP server at /mcp (read-only tools behind access tokens). Allowed Host headers
    # (comma-separated, `host` or `host:*` for any port); empty in development means localhost and
    # 127.0.0.1, and empty in production refuses every request (set it to your public host name).
    MCP_ENABLED: bool = True
    MCP_ALLOWED_HOSTS: Annotated[list[str], NoDecode] = []

    # OpenTelemetry traces and metrics (app/telemetry). Off: no exporter is built and nothing is
    # sent. Endpoints come from OTEL_EXPORTER_OTLP_TRACES_ENDPOINT / ..._METRICS_ENDPOINT.
    OTEL_ENABLED: bool = False

    # Hosted mode (the public demo): daily question caps per user and overall (UTC days), and
    # tighter project and document limits. Off by default; self-hosted installs are unaffected.
    HOSTED_MODE: bool = False
    HOSTED_QUESTIONS_PER_USER_PER_DAY: int = 30
    HOSTED_QUESTIONS_PER_DAY: int = 500
    HOSTED_MAX_PROJECTS_PER_USER: int = 3
    HOSTED_MAX_DOCUMENTS_PER_USER: int = 200

    # Dev-only static bearer token for the eval harness (eval/). Never valid in production.
    EVAL_AUTH_TOKEN: str = ""
    EVAL_USER_ID: str = "eval-user"

    @field_validator(
        "CLERK_AUTHORIZED_PARTIES", "CORS_ORIGINS", "GIT_HOSTS", "MCP_ALLOWED_HOSTS", mode="before"
    )
    @classmethod
    def _split_csv(cls, value):
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        return value

    @field_validator("EVAL_AUTH_TOKEN")
    @classmethod
    def _eval_token_length(cls, value: str) -> str:
        if value and len(value) < 32:
            raise ValueError("EVAL_AUTH_TOKEN must be at least 32 characters")
        return value

    @model_validator(mode="after")
    def _stuck_outlasts_task_limit(self):
        if self.INGEST_STUCK_MINUTES * 60 <= self.INGEST_TIME_LIMIT_S:
            raise ValueError(
                "INGEST_STUCK_MINUTES must be longer than INGEST_TIME_LIMIT_S, or the reconciler "
                "re-enqueues documents that are still being ingested"
            )
        return self

    @model_validator(mode="after")
    def _hybrid_needs_mongot(self):
        if self.RETRIEVAL_MODE == "hybrid" and not self.MONGOT_ENABLED:
            raise ValueError("RETRIEVAL_MODE=hybrid needs MONGOT_ENABLED=true (mongot full-text)")
        return self

    @model_validator(mode="after")
    def _require_production_config(self):
        if self.ENV == "production":
            required = (
                "CLERK_ISSUER_URL",
                "CLERK_AUTHORIZED_PARTIES",
                "CORS_ORIGINS",
                "CLERK_WEBHOOK_SECRET",
            )
            missing = [name for name in required if not getattr(self, name)]
            if missing:
                raise ValueError(f"missing required production settings: {', '.join(missing)}")
            if self.EVAL_AUTH_TOKEN:
                raise ValueError("EVAL_AUTH_TOKEN must not be set in production")
        return self

    @property
    def authorized_parties(self) -> list[str]:
        """`azp` values we accept; the local dev server when unset in development."""
        if self.CLERK_AUTHORIZED_PARTIES:
            return self.CLERK_AUTHORIZED_PARTIES
        return DEV_ORIGINS if self.ENV == "development" else []

    @property
    def mcp_allowed_hosts(self) -> list[str]:
        """Host headers the MCP endpoint accepts; localhost when unset in development."""
        if self.MCP_ALLOWED_HOSTS:
            return self.MCP_ALLOWED_HOSTS
        if self.ENV == "development":
            return ["localhost", "localhost:*", "127.0.0.1", "127.0.0.1:*"]
        return []

    @property
    def cors_origins(self) -> list[str]:
        if self.CORS_ORIGINS:
            return self.CORS_ORIGINS
        return DEV_ORIGINS if self.ENV == "development" else []


settings = Settings()
