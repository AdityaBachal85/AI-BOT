from __future__ import annotations

from qdrant_client import QdrantClient

from companyai import checks, stores
from companyai.config import Settings


def test_missing_secrets_stop_before_connecting():
    results = checks.run_checks(Settings(_env_file=None))
    assert len(results) == 1
    assert not results[0].ok
    assert "PIPELINE_DB_PASSWORD" in results[0].detail


def test_unreachable_services_fail_without_raising(unreachable):
    results = checks.run_checks(unreachable)
    assert [r.ok for r in results] == [False, False, False]
    assert all(r.detail for r in results)


def test_qdrant_ok(monkeypatch, unreachable):
    monkeypatch.setattr(stores, "qdrant", lambda settings: QdrantClient(":memory:"))
    result = checks.check_qdrant(unreachable)
    assert result.ok, result.detail
    assert "0 collection(s)" in result.detail


def test_s3_bucket_missing_then_created(s3_settings):
    before = checks.check_s3(s3_settings)
    assert not before.ok
    assert "run init" in before.detail

    assert checks.init_storage(s3_settings) == [f"S3 bucket '{s3_settings.s3_bucket}' created"]
    assert checks.check_s3(s3_settings).ok

    # Running init again changes nothing.
    assert checks.init_storage(s3_settings) == [f"S3 bucket '{s3_settings.s3_bucket}' already exists"]
