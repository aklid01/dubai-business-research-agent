import os
from dataclasses import dataclass, field
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    azure_endpoint: str
    azure_api_key: str = field(repr=False)
    azure_deployment: str = "gpt-4o-mini"
    azure_api_version: str = "2024-12-01-preview"
    tavily_api_key: str = field(default="", repr=False)
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    db_path: str = "./research.db"
    fake_mode: bool = True
    artifacts_dir: str = "artifacts"

    def safe_dict(self) -> dict:
        return {
            "azure_endpoint": self.azure_endpoint,
            "azure_deployment": self.azure_deployment,
            "azure_api_version": self.azure_api_version,
            "azure_api_key": "set" if self.azure_api_key else "unset",
            "tavily_api_key": "set" if self.tavily_api_key else "unset",
            "app_host": self.app_host,
            "app_port": self.app_port,
            "fake_mode": self.fake_mode,
        }


def _int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


@lru_cache
def get_settings() -> Settings:
    azure_key = os.getenv("AZURE_OPENAI_API_KEY", "").strip()
    return Settings(
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "").strip(),
        azure_api_key=azure_key,
        azure_deployment=os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini").strip(),
        azure_api_version=os.getenv(
            "AZURE_OPENAI_API_VERSION", "2024-12-01-preview"
        ).strip(),
        tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
        app_host=os.getenv("APP_HOST", "127.0.0.1").strip(),
        app_port=_int("APP_PORT", 8000),
        db_path=os.getenv("DB_PATH", "./research.db").strip(),
        fake_mode=os.getenv("FAKE_MODE", "").strip() == "1" or not azure_key,
        artifacts_dir=os.getenv("ARTIFACTS_DIR", "artifacts").strip(),
    )
