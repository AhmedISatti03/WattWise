from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="WATTWISE_", env_file=BACKEND_ROOT / ".env", extra="ignore"
    )
    database_url: str = "sqlite:///./var/wattwise.db"
    enable_demo_api: bool = False
    enable_local_assistant: bool = False
    allow_insecure_loopback: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: [
        "http://localhost:5173", "http://127.0.0.1:5173"
    ])
    fixture_directory: Path = REPO_ROOT / "docs/api/examples/v0.1"

    @field_validator("cors_origins")
    @classmethod
    def require_exact_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            url = urlsplit(origin)
            if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
                    or origin != f"{url.scheme}://{url.netloc}" or "*" in origin):
                raise ValueError("Use exact frontend origins such as https://wattwise.example.")
        return origins

    def account_origins(self) -> list[str]:
        return [origin for origin in self.cors_origins
                if origin.startswith("https://") or (
                    self.allow_insecure_loopback and urlsplit(origin).hostname in LOOPBACK_HOSTS
                )]
