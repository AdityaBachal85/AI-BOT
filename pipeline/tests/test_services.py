"""Integration tests against the real services from docker compose.

Run with the services up:  uv run pytest -m integration
"""

from __future__ import annotations

import uuid

import pytest
from qdrant_client import models

from companyai import checks, stores
from companyai.config import get_settings

pytestmark = pytest.mark.integration


@pytest.fixture
def settings():
    s = get_settings()
    if s.missing_secrets():
        pytest.fail(f"Set these in .env first: {', '.join(s.missing_secrets())}")
    return s


def test_all_checks_pass(settings):
    checks.init_storage(settings)
    results = checks.run_checks(settings)
    assert all(r.ok for r in results), "\n".join(f"{r.name}: {r.detail}" for r in results)


def test_postgres_has_pgvector(settings):
    with stores.postgres(settings) as conn:
        row = conn.execute(
            "SELECT default_version FROM pg_available_extensions WHERE name = 'vector'"
        ).fetchone()
    assert row, "pgvector extension is not available in this PostgreSQL"


def test_s3_round_trip(settings):
    checks.init_storage(settings)
    client = stores.s3(settings)
    key = f"_tests/{uuid.uuid4()}.txt"
    client.put_object(Bucket=settings.s3_bucket, Key=key, Body="नमस्ते, hello".encode())
    try:
        body = client.get_object(Bucket=settings.s3_bucket, Key=key)["Body"].read().decode()
        assert body == "नमस्ते, hello"
    finally:
        client.delete_object(Bucket=settings.s3_bucket, Key=key)


def test_qdrant_round_trip(settings):
    client = stores.qdrant(settings)
    name = f"test_{uuid.uuid4().hex[:8]}"
    try:
        client.create_collection(
            name, vectors_config=models.VectorParams(size=3, distance=models.Distance.COSINE)
        )
        client.upsert(
            name,
            points=[
                models.PointStruct(id=1, vector=[1, 0, 0], payload={"text": "price list"}),
                models.PointStruct(id=2, vector=[0, 1, 0], payload={"text": "leave policy"}),
            ],
            wait=True,
        )
        hits = client.query_points(name, query=[0.9, 0.1, 0], limit=1).points
        assert hits[0].payload["text"] == "price list"
    finally:
        client.delete_collection(name)
        client.close()
