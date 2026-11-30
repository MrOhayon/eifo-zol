"""Request body caps: 1 MiB app-wide, the ingest route keeps its own larger limit.

The 413 checks run without a database (the body limit rejects the request before any
dependency runs). The ingest check needs TEST_DATABASE_URL (or --db-url).
"""

from __future__ import annotations

import json
from pathlib import Path

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.api import ingest
from app.core.config import settings
from app.main import MAX_JSON_BODY_BYTES, app

PRICE_NAME = "PriceFull7290027600007-001-036-20261129-030000.xml"


def _big_json(field: str, size: int) -> bytes:
    return json.dumps({field: "x" * size}).encode()


@pytest.fixture
def bare_client():
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.mark.parametrize("path", ["/v1/auth/device", "/v1/basket"])
def test_json_body_over_cap_is_413(bare_client, path: str) -> None:
    body = _big_json("device_id", MAX_JSON_BODY_BYTES + 1024)
    resp = bare_client.post(
        path, content=body, headers={"Content-Type": "application/json"}
    )
    # Starlette answers an oversized Content-Length with a plain-text 413 before the
    # route runs (nginx answers first in production anyway, at 1m).
    assert resp.status_code == 413
    assert "Content Too Large" in resp.text


def test_chunked_json_body_over_cap_is_413(bare_client) -> None:
    """No Content-Length: the limit is enforced while the body streams in."""

    def chunks():
        piece = b" " * 65536
        yield b'{"device_id": "a"'
        for _ in range(MAX_JSON_BODY_BYTES // len(piece) + 2):
            yield piece
        yield b"}"

    resp = bare_client.post(
        "/v1/auth/device",
        content=chunks(),
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 413
    assert resp.json() == {"detail": "Content Too Large"}


def test_json_body_under_cap_reaches_validation(bare_client) -> None:
    resp = bare_client.post(
        "/v1/auth/device",
        content=_big_json("device_id", 4096),
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 422


def test_ingest_route_limit_overrides_app_cap() -> None:
    route = next(r for r in ingest.router.routes if r.path == "/ingest/files")
    assert route.max_body_size > MAX_JSON_BODY_BYTES
    assert app.max_body_size == MAX_JSON_BODY_BYTES


@pytest.fixture
def queue():
    redis = fakeredis.FakeRedis(server=fakeredis.FakeServer())
    app.dependency_overrides[ingest.get_redis] = lambda: redis
    try:
        yield redis
    finally:
        app.dependency_overrides.pop(ingest.get_redis, None)


def test_ingest_upload_bigger_than_app_cap_is_accepted(
    client, ingest_headers, queue, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "raw_archive_dir", tmp_path / "raw")
    padding = b"<Item><ItemName>x</ItemName></Item>" * (2 * MAX_JSON_BODY_BYTES // 35)
    content = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n<Root><ChainId>7290027600007</ChainId>'
        b"<Items>" + padding + b"</Items></Root>\n"
    )
    assert len(content) > 2 * MAX_JSON_BODY_BYTES
    resp = client.post(
        "/v1/ingest/files",
        headers=ingest_headers,
        data={"chain_slug": "SHUFERSAL"},
        files={"file": (PRICE_NAME, content, "application/octet-stream")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"file_name": PRICE_NAME, "status": "queued"}
    assert queue.llen(ingest.QUEUE_KEY) == 1
