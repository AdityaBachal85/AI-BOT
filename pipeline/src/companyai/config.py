"""Settings, from environment variables and the repository's .env file.

All names start with COMPANYAI_ so they never clash with the chat app's settings in the
same .env (for example COMPANYAI_OLLAMA_URL, not OLLAMA_URL, which the Docker setup uses).
Relative paths are relative to the repository root, wherever the command runs.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
    model_config = SettingsConfigDict(env_prefix="COMPANYAI_", extra="ignore", env_ignore_empty=True)

    # Folder with the company documents.
    docs_dir: Path = Path("company-docs")
    # The test set: real questions with known answers (see eval/README.md).
    questions_file: Path = Path("eval/questions.csv")
    # The search index (one SQLite file). data/ is not uploaded to GitHub.
    index_file: Path = Path("data/companyai/index.db")

    # The local Ollama app, and the embedding model it serves.
    ollama_url: str = "http://127.0.0.1:11434"
    embed_model: str = "bge-m3"
    # The model that writes answers, and how much text it can read at once (tokens).
    chat_model: str = "gemma4:e2b"
    context_length: int = 8192
    # Answers: passages per question, and the gate: if the best passage's similarity to the
    # question is below this, the reply is "not in the documents" without asking the model.
    # Tune it with:  companyai eval --answers   (0 turns the gate off).
    passages: int = 5
    min_relevance: float = 0.0
    company_name: str = "our company"

    @field_validator("ollama_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        return value.rstrip("/")

    def resolved(self, root: Path | None) -> Settings:
        if root is None:
            return self
        update = {
            name: root / getattr(self, name)
            for name in ("docs_dir", "questions_file", "index_file")
            if not getattr(self, name).is_absolute()
        }
        return self.model_copy(update=update)

    def sample(self) -> Settings:
        """The practice set in eval/sample/ (made-up documents), with its own index."""
        folder = self.questions_file.parent / "sample"
        return self.model_copy(
            update={
                "docs_dir": folder / "company-docs",
                "questions_file": folder / "questions.csv",
                "index_file": self.index_file.with_name("sample-index.db"),
            }
        )


@lru_cache
def get_settings() -> Settings:
    return Settings(_env_file=find_env_file()).resolved(find_repo_root())
