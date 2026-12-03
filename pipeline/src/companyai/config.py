"""Settings, read from environment variables and the repository's .env file.

Inside Docker, docker compose passes the variables (service names as hosts).
On a developer machine, the .env at the repository root is found automatically
and the services are reached on localhost through the ports compose publishes.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DB_NAME = "companyai"
DB_USER = "companyai"


def find_repo_root(start: Path | None = None) -> Path | None:
    """The folder with docker-compose.yml: this directory or a parent, if any."""
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / "docker-compose.yml").is_file():
            return folder
    return None


def find_env_file(start: Path | None = None) -> Path | None:
    """The .env next to docker-compose.yml in this directory or a parent, if any."""
    root = find_repo_root(start)
    if root and (root / ".env").is_file():
        return root / ".env"
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", env_ignore_empty=True)

    # Qdrant (vector database)
    qdrant_url: str | None = None
    qdrant_port: int = 6333
    qdrant_api_key: SecretStr | None = None

    # PostgreSQL (structured data: prices, inventory, logs)
    pipeline_db_host: str = "localhost"
    pipeline_db_port: int = 5432
    pipeline_db_password: SecretStr | None = None

    # S3-compatible storage for the original documents.
    # Local: SeaweedFS from docker compose. AWS: set S3_URL=https://s3.<region>.amazonaws.com
    s3_url: str | None = None
    s3_port: int = 8333
    s3_region: str = "us-east-1"
    s3_access_key: SecretStr | None = None
    s3_secret_key: SecretStr | None = None
    s3_bucket: str = "company-docs"

    # Folder with the company documents to ingest.
    docs_dir: Path = Path("company-docs")

    # The test set: real questions with known answers (see eval/README.md).
    questions_file: Path = Path("eval/questions.csv")

    @field_validator("qdrant_url", "s3_url")
    @classmethod
    def _strip_slash(cls, value: str | None) -> str | None:
        return value.rstrip("/") if value else value

    @property
    def qdrant_endpoint(self) -> str:
        return self.qdrant_url or f"http://localhost:{self.qdrant_port}"

    @property
    def s3_endpoint(self) -> str:
        return self.s3_url or f"http://localhost:{self.s3_port}"

    def missing_secrets(self) -> list[str]:
        """Names of required secrets that are not set."""
        required = {
            "QDRANT_API_KEY": self.qdrant_api_key,
            "PIPELINE_DB_PASSWORD": self.pipeline_db_password,
            "S3_ACCESS_KEY": self.s3_access_key,
            "S3_SECRET_KEY": self.s3_secret_key,
        }
        return [name for name, value in required.items() if not value or not value.get_secret_value()]


@lru_cache
def get_settings() -> Settings:
    root = find_repo_root()
    settings = Settings(_env_file=find_env_file())
    if root:
        # Relative paths are relative to the repository root, wherever the command runs.
        if not settings.docs_dir.is_absolute():
            settings.docs_dir = root / settings.docs_dir
        if not settings.questions_file.is_absolute():
            settings.questions_file = root / settings.questions_file
    return settings
