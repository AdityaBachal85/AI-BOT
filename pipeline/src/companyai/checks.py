"""Health checks and one-time initialisation for the storage services."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version as package_version

from botocore.exceptions import ClientError

from companyai import stores
from companyai.config import Settings


@dataclass
class Result:
    name: str
    ok: bool
    detail: str


def _short(error: Exception) -> str:
    text = str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__
    return text[:200]


def check_postgres(settings: Settings) -> Result:
    name = f"PostgreSQL  {settings.pipeline_db_host}:{settings.pipeline_db_port}"
    try:
        with stores.postgres(settings) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
        return Result(name, True, f"version {version}")
    except Exception as e:
        return Result(name, False, _short(e))


def check_qdrant(settings: Settings) -> Result:
    name = f"Qdrant      {settings.qdrant_endpoint}"
    try:
        client = stores.qdrant(settings)
        try:
            version = client.info().version
            count = len(client.get_collections().collections)
        finally:
            client.close()
        detail = f"version {version}, {count} collection(s)"
        client_version = package_version("qdrant-client")
        if version.split(".")[:2] != client_version.split(".")[:2]:
            detail += f" (warning: Python client is {client_version}; keep the same major.minor)"
        return Result(name, True, detail)
    except Exception as e:
        return Result(name, False, _short(e))


def check_s3(settings: Settings) -> Result:
    name = f"S3 storage  {settings.s3_endpoint}"
    try:
        client = stores.s3(settings)
        client.list_buckets()
        try:
            client.head_bucket(Bucket=settings.s3_bucket)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchBucket", "NotFound"):
                return Result(name, False, f"bucket '{settings.s3_bucket}' missing: run init")
            raise
        return Result(name, True, f"bucket '{settings.s3_bucket}' ready")
    except Exception as e:
        return Result(name, False, _short(e))


CHECKS: list[Callable[[Settings], Result]] = [check_postgres, check_qdrant, check_s3]


def run_checks(settings: Settings) -> list[Result]:
    missing = settings.missing_secrets()
    if missing:
        return [Result("Settings", False, f"not set in .env: {', '.join(missing)}")]
    return [check(settings) for check in CHECKS]


def init_storage(settings: Settings) -> list[str]:
    """Create what the later phases expect to exist. Safe to run any number of times."""
    done = []
    client = stores.s3(settings)
    try:
        client.head_bucket(Bucket=settings.s3_bucket)
        done.append(f"S3 bucket '{settings.s3_bucket}' already exists")
    except ClientError as e:
        if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket", "NotFound"):
            raise
        client.create_bucket(Bucket=settings.s3_bucket)
        done.append(f"S3 bucket '{settings.s3_bucket}' created")
    return done
