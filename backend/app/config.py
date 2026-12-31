from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_secret_key: str = "legalguard-dev-secret-key-please-change-in-production"
    auth_token_expire_minutes: int = 480
    auth_cookie_name: str = "lg_access_token"
    auth_cookie_secure: bool = False
    auth_max_failed_attempts: int = 5
    auth_lockout_minutes: int = 15
    cors_allow_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000"
    database_url: str = "sqlite:///./data/legalguard.db"
    data_dir: str = "./data"
    file_retention_days: int = 7

    # OpenAI-compatible External LLM defaults
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_main_model: str = "deepseek-flash"
    llm_verifier_model: str = "deepseek-v4-pro"
    llm_fast_model: str = "deepseek-flash"
    llm_timeout_seconds: int = 90
    llm_max_concurrency: int = 8
    audit_speed_mode: str = "BALANCED"  # FAST | BALANCED | THOROUGH

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        (p / "uploads").mkdir(parents=True, exist_ok=True)
        (p / "exports").mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
