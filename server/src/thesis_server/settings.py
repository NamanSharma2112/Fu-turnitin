"""Settings, all read from environment variables that start with THESIS_."""

from __future__ import annotations

from functools import cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LARGEST_UPLOAD = 200 * 1024 * 1024  # whatever the settings say


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="THESIS_", env_ignore_empty=True, extra="ignore")

    database_url: PostgresDsn
    public_url: str = "http://localhost:8000"  # the address people type into their browser
    files: Path = Path("data/files")
    web: Path | None = None  # the built web pages
    largest_upload: int = Field(default=50 * 1024 * 1024, gt=0, le=LARGEST_UPLOAD)
    contact_email: str | None = None  # of whoever runs the server. Sent to Crossref, which is faster with one
    openalex_key: SecretStr | None = None

    @field_validator("public_url")
    @classmethod
    def _is_an_address(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path.strip("/") or parts.query:
            raise ValueError("must look like https://thesis.example.org")
        if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1"):
            raise ValueError("must start with https://, because passwords are sent to it")
        return f"{parts.scheme}://{parts.netloc}".lower()

    @property
    def is_https(self) -> bool:
        return self.public_url.startswith("https://")

    @property
    def is_local(self) -> bool:
        return urlsplit(self.public_url).hostname in ("localhost", "127.0.0.1")


@cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # read from the environment
