from __future__ import annotations

import socket

import pytest

from companyai.config import Settings, get_settings


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(autouse=True)
def _clean_settings_cache():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def unreachable() -> Settings:
    """Settings with all secrets set, pointing at ports where nothing listens."""
    port = free_port()
    return Settings(
        _env_file=None,
        qdrant_url=f"http://127.0.0.1:{port}",
        qdrant_api_key="k",
        pipeline_db_host="127.0.0.1",
        pipeline_db_port=port,
        pipeline_db_password="p",
        s3_url=f"http://127.0.0.1:{port}",
        s3_access_key="a",
        s3_secret_key="s",
    )


@pytest.fixture(scope="session")
def s3_server():
    """A local S3 API (moto) for unit tests."""
    from moto.server import ThreadedMotoServer

    port = free_port()
    server = ThreadedMotoServer(ip_address="127.0.0.1", port=port, verbose=False)
    server.start()
    yield f"http://127.0.0.1:{port}"
    server.stop()


@pytest.fixture
def s3_settings(s3_server, unreachable) -> Settings:
    return unreachable.model_copy(update={"s3_url": s3_server, "s3_bucket": f"test-{free_port()}"})
