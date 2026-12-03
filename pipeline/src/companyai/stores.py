"""Clients for the three storage services. Each call opens a new client."""

from __future__ import annotations

import warnings

import boto3
import psycopg
from botocore.config import Config
from qdrant_client import QdrantClient

from companyai.config import DB_NAME, DB_USER, Settings


def _secret(value) -> str | None:
    return value.get_secret_value() if value else None


def qdrant(settings: Settings) -> QdrantClient:
    with warnings.catch_warnings():
        # Plain HTTP is expected inside the Docker network; TLS is added at the edge in production.
        warnings.filterwarnings("ignore", message=".*insecure connection.*")
        # The version check is done in checks.check_qdrant, with a clear message.
        return QdrantClient(
            url=settings.qdrant_endpoint,
            api_key=_secret(settings.qdrant_api_key),
            timeout=10,
            check_compatibility=False,
        )


def postgres(settings: Settings) -> psycopg.Connection:
    return psycopg.connect(
        host=settings.pipeline_db_host,
        port=settings.pipeline_db_port,
        dbname=DB_NAME,
        user=DB_USER,
        password=_secret(settings.pipeline_db_password),
        connect_timeout=5,
    )


def s3(settings: Settings):
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        region_name=settings.s3_region,
        aws_access_key_id=_secret(settings.s3_access_key),
        aws_secret_access_key=_secret(settings.s3_secret_key),
        config=Config(
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=30,
            retries={"max_attempts": 2},
        ),
    )
