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
    database_url: str = "sqlite:///./data/legalguard.db"
    data_dir: str = "./data"
    file_retention_days: int = 7

    # OpenAI-compatible External LLM defaults
    llm_api_key: str = ""
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_main_model: str = "deepseek-chat"
    llm_verifier_model: str = "deepseek-chat"
    llm_fast_model: str = "deepseek-chat"
    llm_timeout_seconds: int = 60
    llm_max_concurrency: int = 4

    @property
    def data_path(self) -> Path:
        p = Path(self.data_dir)
        p.mkdir(parents=True, exist_ok=True)
        (p / "uploads").mkdir(parents=True, exist_ok=True)
        (p / "exports").mkdir(parents=True, exist_ok=True)
        (p / "sample_docs").mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()
