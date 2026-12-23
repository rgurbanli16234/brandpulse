"""Application settings, loaded from environment variables (and a .env file)."""

from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Insecure value used by local development only. Production refuses to boot with it.
DEV_JWT_SECRET = "dev-secret-change-me"
# Minimum length accepted for a production JWT signing key.
MIN_PRODUCTION_JWT_SECRET_LENGTH = 32
# Dev-only convenience pattern; ignored in production unless the operator sets a
# different CORS_ORIGIN_REGEX explicitly.
DEV_CORS_ORIGIN_REGEX = r"http://(localhost|127\.0\.0\.1)(:\d+)?"
# Render mounts the persistent disk here; SQLite must live below this directory so
# the database survives restarts.
DEFAULT_DATA_DIR = "/var/data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    app_name: str = "SentrioPulse"

    # "development" (default) or "production". In production insecure defaults are
    # rejected at startup instead of silently leaking into a deploy.
    environment: str = "development"

    # Single database; swap to Postgres by setting DATABASE_URL.
    database_url: str = "sqlite:///./brandpulse.db"

    # Persistent-disk mount point (Render). In production the SQLite file must live
    # below this directory; the app refuses to start otherwise.
    data_dir: str = DEFAULT_DATA_DIR
    enforce_persistent_disk: bool = True
    # The Render free plan has no persistent disk, so production may deliberately
    # run on an ephemeral path. When true the "must live under DATA_DIR" guard is
    # bypassed and a loud startup warning is logged: all data is lost on restart
    # or redeploy. Keep false for any deployment that stores real customer data.
    allow_ephemeral_db: bool = False

    # Auth
    jwt_secret: str = DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 days
    min_password_length: int = 8
    # Public URL used to build password-reset links sent by email.
    public_base_url: str = "http://localhost:8080"

    # Small-launch caps.
    max_users: int = 20
    # Shared invite code required to register. Empty -> open registration (dev only).
    invite_code: str | None = None
    # Optional demo/owner account created at startup; never counts toward MAX_USERS.
    seed_account_email: str | None = None
    seed_account_password: str | None = None

    # Per-business limits (env configurable, with sane small-launch defaults).
    limit_mentions_per_business: int = 5000
    csv_max_bytes: int = 2 * 1024 * 1024  # 2 MB
    csv_max_rows: int = 2000
    max_keywords: int = 20
    max_sources: int = 5

    # Rate limiting for login / register (per IP and per email).
    auth_rate_limit_attempts: int = 10
    auth_rate_limit_window_seconds: int = 300  # 5 minutes

    # Password reset tokens.
    password_reset_expire_minutes: int = 60

    # Backups (SQLite backup API -> <data_dir>/backups, keep the last N).
    backups_keep: int = 3
    backup_interval_hours: int = 24

    # Optional admin-only backup download, disabled unless explicitly enabled.
    admin_emails: str = ""
    enable_admin_backup_download: bool = False

    # CORS (comma-separated origins). Includes the Vite dev server on 8080.
    cors_origins: str = (
        "http://localhost:8080,http://127.0.0.1:8080,"
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000"
    )
    # Dev convenience: accept any localhost / 127.0.0.1 origin on any port.
    # Ignored in production (see effective_cors_origin_regex) so a deploy never
    # accepts localhost origins; set CORS_ORIGIN_REGEX explicitly to override.
    cors_origin_regex: str = DEV_CORS_ORIGIN_REGEX

    # Analyzer: "rules" (default, zero downloads), "groq" (AI via Groq; silently
    # falls back to rules when the key is missing or a call fails), or "hf".
    analyzer: str = "rules"
    hf_model: str = "cardiffnlp/twitter-xlm-roberta-base-sentiment"

    # Hosted deployments: serve an already-built SPA from this directory at "/".
    # Unset locally (the Vite dev server serves the frontend instead).
    frontend_dir: str | None = None
    # Seed demo data on startup when the database has no business yet.
    auto_seed: bool = False

    # Pipeline / clustering / scoring thresholds
    pipeline_interval_minutes: int = 15
    # How often connected Instagram accounts are polled for new comments. The sync
    # also applies the business's Auto-Reply mode (manual / positive / auto).
    instagram_sync_interval_minutes: int = 15
    enable_scheduler: bool = True
    clustering_threshold: float = 0.62
    clustering_window_hours: int = 48
    spike_multiplier: float = 2.0
    alert_cooldown_minutes: int = 60

    # Alert delivery (all optional; in-app alerts always work)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None

    # Optional LLM summary for alerts (template summary is the default).
    llm_api_key: str | None = None

    # Groq AI (sentiment + topic classification, screenshot reading, reply drafting).
    # Optional: when GROQ_API_KEY is unset every AI feature silently falls back to the
    # rules analyzer / templated replies, so the app keeps working end to end.
    groq_api_key: str | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # Groq retired the Llama chat models; the OpenAI gpt-oss models are the
    # currently available production models. Confirm with GET /openai/v1/models.
    groq_model: str = "openai/gpt-oss-120b"
    # Tried automatically when the primary chat model is unavailable (e.g. a
    # retired model returning 404), so a bad model name never disables the AI.
    groq_fallback_model: str = "openai/gpt-oss-20b"
    # Multimodal model used to read review screenshots (no Tesseract in the image).
    # Groq decommissioned the Llama 3.2 vision models and the Llama 4 vision models
    # are not available on every account; qwen is the active multimodal model that
    # accepts an image + JSON mode. Confirm with GET /openai/v1/models.
    groq_vision_model: str = "qwen/qwen3.8-27b"
    groq_timeout_seconds: float = 20.0
    # Maximum size of a single screenshot upload.
    screenshot_max_bytes: int = 8 * 1024 * 1024  # 8 MB

    # Instagram (Meta) OAuth. Credentials are centralized here so an end user only
    # clicks "Connect Instagram". Unset -> the connect flow reports "not configured".
    meta_app_id: str | None = None
    meta_app_secret: str | None = None
    meta_redirect_uri: str | None = None
    # Facebook Login for Business "configuration id" (Unified login). Meta rejects the
    # authorization dialog without it ("Feature Unavailable"). Set to "" to omit it.
    meta_login_config_id: str | None = "1582954399885349"
    meta_graph_version: str = "v21.0"

    # Optional egress proxy for the instagrapi (private API) Instagram calls. When
    # set, every instagrapi client routes its HTTP traffic through it — used to run
    # logins, syncs and replies from a residential IP instead of the host's data
    # centre IP. Format: scheme://[user:pass@]host:port (http or socks5). Empty ->
    # direct connection (default).
    instagram_proxy_url: str | None = None

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

    @property
    def groq_enabled(self) -> bool:
        """True when a Groq API key is configured."""
        return bool((self.groq_api_key or "").strip())

    @property
    def meta_configured(self) -> bool:
        """True when the centralized Meta app credentials are present."""
        return bool((self.meta_app_id or "").strip() and (self.meta_app_secret or "").strip())

    @property
    def admin_email_list(self) -> list[str]:
        return [e.strip().lower() for e in self.admin_emails.split(",") if e.strip()]

    @property
    def effective_invite_code(self) -> str | None:
        """The invite code to enforce, or None when registration is open."""
        value = (self.invite_code or "").strip()
        return value or None

    @property
    def effective_instagram_proxy(self) -> str | None:
        """The instagrapi egress proxy URL, or None when Instagram goes direct."""
        value = (self.instagram_proxy_url or "").strip()
        return value or None

    def is_admin_email(self, email: str | None) -> bool:
        return bool(email) and email.strip().lower() in self.admin_email_list

    @model_validator(mode="after")
    def _reject_insecure_production_defaults(self) -> "Settings":
        """Refuse to start in production with an insecure JWT signing key."""
        if not self.is_production:
            return self
        if self.jwt_secret == DEV_JWT_SECRET:
            raise ValueError(
                "JWT_SECRET is still the development default. Set JWT_SECRET to a long "
                "random value (e.g. `python -c \"import secrets; print(secrets.token_urlsafe(48))\"`) "
                "or run with ENVIRONMENT=development."
            )
        if len(self.jwt_secret) < MIN_PRODUCTION_JWT_SECRET_LENGTH:
            raise ValueError(
                f"JWT_SECRET must be at least {MIN_PRODUCTION_JWT_SECRET_LENGTH} characters "
                "in production."
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def effective_cors_origin_regex(self) -> str | None:
        """The CORS origin regex to apply, or None to disable regex matching.

        Production never inherits the built-in dev pattern, so a deploy cannot
        accidentally accept localhost origins. An operator can still opt in by
        setting CORS_ORIGIN_REGEX to a *different* value.
        """
        value = (self.cors_origin_regex or "").strip()
        if not value:
            return None
        if self.is_production and value == DEV_CORS_ORIGIN_REGEX:
            return None
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
