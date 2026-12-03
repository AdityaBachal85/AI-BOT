from __future__ import annotations

from pathlib import Path

from companyai.config import Settings, find_env_file, get_settings


def test_defaults():
    s = Settings(_env_file=None)
    assert s.ollama_url == "http://127.0.0.1:11434"
    assert s.embed_model == "bge-m3"
    assert s.index_file == Path("data/companyai/index.db")


def test_settings_use_their_own_prefix_and_ignore_chat_app_names(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://host.docker.internal:11434")  # the Docker chat app's
    monkeypatch.setenv("EMBEDDING_MODEL", "embeddinggemma")  # the chat app's
    monkeypatch.setenv("COMPANYAI_OLLAMA_URL", "http://10.0.0.5:11434/")
    s = Settings(_env_file=None)
    assert s.ollama_url == "http://10.0.0.5:11434"
    assert s.embed_model == "bge-m3"


def test_find_env_file_walks_up_to_the_compose_folder(tmp_path):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    nested = tmp_path / "pipeline" / "src"
    nested.mkdir(parents=True)
    assert find_env_file(nested) is None  # no .env yet
    (tmp_path / ".env").write_text("COMPANYAI_EMBED_MODEL=x\n")
    assert find_env_file(nested) == tmp_path / ".env"


def test_find_env_file_outside_a_repo(tmp_path):
    assert find_env_file(tmp_path) is None


def test_get_settings_reads_repo_env_and_resolves_paths(tmp_path, monkeypatch):
    monkeypatch.delenv("COMPANYAI_EMBED_MODEL", raising=False)
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    (tmp_path / ".env").write_text('COMPANYAI_EMBED_MODEL=from-env-file\nCOMPANY_NAME="Ignored Co"\n')
    work = tmp_path / "pipeline"
    work.mkdir()
    monkeypatch.chdir(work)
    s = get_settings()
    assert s.embed_model == "from-env-file"
    assert s.docs_dir == tmp_path / "company-docs"
    assert s.questions_file == tmp_path / "eval" / "questions.csv"
    assert s.index_file == tmp_path / "data" / "companyai" / "index.db"


def test_environment_beats_env_file(tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    (tmp_path / ".env").write_text("COMPANYAI_EMBED_MODEL=from-file\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COMPANYAI_EMBED_MODEL", "from-environment")
    assert get_settings().embed_model == "from-environment"


def test_absolute_paths_are_kept(tmp_path):
    s = Settings(_env_file=None, docs_dir=tmp_path / "docs").resolved(Path("/repo"))
    assert s.docs_dir == tmp_path / "docs"
    assert s.index_file == Path("/repo/data/companyai/index.db")


def test_sample_settings_have_their_own_index(tmp_path):
    s = Settings(_env_file=None).resolved(tmp_path).sample()
    assert s.docs_dir == tmp_path / "eval" / "sample" / "company-docs"
    assert s.questions_file == tmp_path / "eval" / "sample" / "questions.csv"
    assert s.index_file == tmp_path / "data" / "companyai" / "sample-index.db"
