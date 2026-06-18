from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    app_name: str = "Elia AI Call Center"
    secret_key: str = "change-me"
    database_url: str = "sqlite:///./elia_call_center.db"
    database_echo: bool = False
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 24
    environment: str = "development"
    api_base_url: str = "http://localhost:8000"
    cors_origins: str = "*"

    # LLM (OpenAI-compatible) for AI/hybrid scenario answers
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"

    # Google Docs append executor (OAuth2 access token with documents scope)
    google_access_token: str | None = None

    # Knowledge base storage for uploaded .md files
    knowledge_base_dir: str = "./knowledge_base"
    http_action_timeout: int = 20
    storage_backend: str = "local"
    storage_bucket: str = "elia-recordings"
    storage_endpoint_url: str | None = None
    storage_region: str = "us-east-1"
    aws_access_key_id: str | None = None
    aws_secret_access_key: str | None = None
    jobs_backend: str = "inline"
    redis_url: str = "redis://redis:6379/0"
    monitoring_enabled: bool = True
    sentry_dsn: str | None = None
    metrics_token: str = "metrics-local"
    secrets_provider: str = "env"
    secret_namespace: str = "elia"
    audit_log_retention_days: int = 180
    seed_demo_data: bool = True

    class Config:
        env_file = ".env"

settings = Settings()
