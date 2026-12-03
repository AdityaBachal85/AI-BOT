from __future__ import annotations

from companyai.config import Settings, find_env_file, get_settings


def test_defaults_point_at_localhost():
    s = Settings(_env_file=None)
    assert s.qdrant_endpoint == "http://localhost:6333"
    assert s.s3_endpoint == "http://localhost:8333"
    assert (s.pipeline_db_host, s.pipeline_db_port) == ("localhost", 5432)


def test_published_ports_follow_env(monkeypatch):
    monkeypatch.setenv("QDRANT_PORT", "7333")
    monkeypatch.setenv("S3_PORT", "9333")
    s = Settings(_env_file=None)
    assert s.qdrant_endpoint == "http://localhost:7333"
    assert s.s3_endpoint == "http://localhost:9333"


def test_explicit_urls_win_and_lose_trailing_slash(monkeypatch):
    monkeypatch.setenv("QDRANT_URL", "http://qdrant:6333/")
    monkeypatch.setenv("S3_URL", "http://seaweedfs:8333/")
    s = Settings(_env_file=None)
    assert s.qdrant_endpoint == "http://qdrant:6333"
    assert s.s3_endpoint == "http://seaweedfs:8333"


def test_empty_secrets_count_as_missing(monkeypatch):
    monkeypatch.setenv("QDRANT_API_KEY", "")
    monkeypatch.setenv("PIPELINE_DB_PASSWORD", "pw")
    s = Settings(_env_file=None)
    assert s.qdrant_api_key is None
    assert s.missing_secrets() == ["QDRANT_API_KEY", "S3_ACCESS_KEY", "S3_SECRET_KEY"]


def test_secrets_are_not_printed():
    s = Settings(_env_file=None, pipeline_db_password="hunter2")
    assert "hunter2" not in repr(s)


def test_find_env_file_walks_up_to_the_compose_folder(tmp_path):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    nested = tmp_path / "pipeline" / "src"
    nested.mkdir(parents=True)
    assert find_env_file(nested) is None  # no .env yet
    (tmp_path / ".env").write_text("QDRANT_API_KEY=abc\n")
    assert find_env_file(nested) == tmp_path / ".env"


def test_find_env_file_outside_a_repo(tmp_path):
    assert find_env_file(tmp_path) is None


def test_get_settings_reads_repo_env_and_resolves_docs_dir(tmp_path, monkeypatch):
    for name in ("QDRANT_API_KEY", "DOCS_DIR"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    (tmp_path / ".env").write_text('QDRANT_API_KEY=from-env-file\nCOMPANY_NAME="Ignored Co"\n')
    work = tmp_path / "pipeline"
    work.mkdir()
    monkeypatch.chdir(work)

    s = get_settings()
    assert s.qdrant_api_key.get_secret_value() == "from-env-file"
    assert s.docs_dir == tmp_path / "company-docs"


def test_environment_beats_env_file(tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    (tmp_path / ".env").write_text("QDRANT_API_KEY=from-file\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("QDRANT_API_KEY", "from-environment")
    assert get_settings().qdrant_api_key.get_secret_value() == "from-environment"


def test_get_settings_resolves_paths_from_repo_root_without_env(tmp_path, monkeypatch):
    (tmp_path / "docker-compose.yml").write_text("services: {}\n")
    nested = tmp_path / "pipeline"
    nested.mkdir()
    monkeypatch.chdir(nested)
    for name in ("DOCS_DIR", "QUESTIONS_FILE"):
        monkeypatch.delenv(name, raising=False)
    s = get_settings()
    assert s.docs_dir == tmp_path / "company-docs"
    assert s.questions_file == tmp_path / "eval" / "questions.csv"
