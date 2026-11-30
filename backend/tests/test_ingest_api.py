"""POST /v1/ingest/files: auth, validation, archive layout, dedup and the Redis queue.

The name parser tests run without a database; the upload tests need TEST_DATABASE_URL
(or --db-url) and use fakeredis plus a temporary RAW_ARCHIVE_DIR.
"""

from __future__ import annotations

import gzip
import hashlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fakeredis
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import ingest
from app.core.config import settings
from app.models import IngestedFile

IL = ZoneInfo("Asia/Jerusalem")
FIXTURES = Path(__file__).resolve().parents[2] / "scraper" / "tests" / "fixtures"
PRICE_NAME = "PriceFull7290027600007-001-036-20261129-030000.xml"
XML = (
    '<?xml version="1.0" encoding="UTF-8"?>\n<Root><ChainId>7290027600007</ChainId>'
    "<Items><Item><ItemName>חלב</ItemName></Item></Items></Root>\n"
).encode()


# --- file names (no database) ------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "file_name", "kind", "store", "ts"),
    [
        (
            "PriceFull7290027600007-001-036-20261129-030000.xml",
            "PriceFull7290027600007-001-036-20261129-030000.xml",
            "pricefull",
            "036",
            datetime(2026, 11, 29, 3, 0, 0, tzinfo=IL),
        ),
        (
            "PriceFull7290027600007-001-036-20261129-030000.gz",
            "PriceFull7290027600007-001-036-20261129-030000.xml",
            "pricefull",
            "036",
            datetime(2026, 11, 29, 3, 0, 0, tzinfo=IL),
        ),
        (
            "promofull7290058140886-001-001-20261129-001129.xml.gz",
            "promofull7290058140886-001-001-20261129-001129.xml",
            "promofull",
            "001",
            datetime(2026, 11, 29, 0, 11, 29, tzinfo=IL),
        ),
        (
            "Stores7290027600007-000-20261129-020.xml",
            "Stores7290027600007-000-20261129-020.xml",
            "stores",
            None,
            datetime(2026, 11, 29, 2, 0, 0, tzinfo=IL),
        ),
        (
            "Stores7290696200003-000-20261129060100-060100.xml",
            "Stores7290696200003-000-20261129060100-060100.xml",
            "stores",
            None,
            datetime(2026, 11, 29, 6, 1, 0, tzinfo=IL),
        ),
        (
            "Price7290875100001-9-202601121522",
            "Price7290875100001-9-202601121522.xml",
            "price",
            "009",
            datetime(2026, 1, 12, 15, 22, 0, tzinfo=IL),
        ),
        (
            "Promo7290875100001-009",
            "Promo7290875100001-009.xml",
            "promo",
            "009",
            None,
        ),
    ],
)
def test_parse_upload_name(raw, file_name, kind, store, ts) -> None:
    parsed = ingest.parse_upload_name(raw)
    assert parsed.file_name == file_name
    assert parsed.kind == kind
    assert parsed.store_code == store
    assert parsed.file_ts == ts


@pytest.mark.parametrize(
    "raw",
    [
        None,
        "",
        "../PriceFull7290027600007-001-036-20261129-030000.xml",
        "..\\PriceFull7290027600007-001-036-20261129-030000.xml",
        "a/PriceFull7290027600007.xml",
        "C:PriceFull7290027600007.xml",
        ".PriceFull7290027600007.xml",
        "PriceFull7290027600007-001.xml.exe",
        "PriceFull7290027600007 001.xml",
        "PriceFull7290027600007.001.xml",
        "Invoice7290027600007-001.xml",
        "PriceFull.xml",
        "PriceFull-7290027600007.xml",
        "PriceFull7290027600007\x00.xml",
        "P" + "riceFull7290027600007" + "0" * 300 + ".xml",
    ],
)
def test_parse_upload_name_rejects(raw) -> None:
    with pytest.raises(ValueError):
        ingest.parse_upload_name(raw)


# --- uploads (database) ------------------------------------------------------------


@pytest.fixture
def queue():
    from app.main import app

    server = fakeredis.FakeServer()
    redis = fakeredis.FakeRedis(server=server)
    app.dependency_overrides[ingest.get_redis] = lambda: redis
    try:
        yield redis
    finally:
        app.dependency_overrides.pop(ingest.get_redis, None)


@pytest.fixture
def archive(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "raw"
    monkeypatch.setattr(settings, "raw_archive_dir", root)
    return root


def _post(client, headers, name: str, content: bytes, slug: str = "SHUFERSAL"):
    return client.post(
        "/v1/ingest/files",
        headers=headers,
        data={"chain_slug": slug},
        files={"file": (name, content, "application/octet-stream")},
    )


def _queued(queue) -> list[str]:
    return [item.decode() for item in queue.lrange(ingest.QUEUE_KEY, 0, -1)]


def _row(db_session: Session, name: str) -> IngestedFile | None:
    db_session.expire_all()
    return db_session.execute(
        select(IngestedFile).where(IngestedFile.file_name == name)
    ).scalar_one_or_none()


def test_upload_raw_xml(client, ingest_headers, queue, archive, db_session) -> None:
    resp = _post(client, ingest_headers, PRICE_NAME, XML, slug="shufersal")
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"file_name": PRICE_NAME, "status": "queued"}

    path = archive / "SHUFERSAL" / "2026-11-29" / f"{PRICE_NAME}.gz"
    assert path.is_file()
    assert gzip.decompress(path.read_bytes()) == XML
    assert not [p for p in path.parent.iterdir() if p.name.endswith(".part")]

    row = _row(db_session, PRICE_NAME)
    assert row is not None
    assert row.status == "queued"
    assert row.chain_slug == "SHUFERSAL"
    assert row.kind == "pricefull"
    assert row.store_code == "036"
    assert row.sha256 == hashlib.sha256(XML).hexdigest()
    assert row.file_ts == datetime(2026, 11, 29, 3, 0, tzinfo=IL)
    assert row.error is None
    assert _queued(queue) == [PRICE_NAME]


def test_upload_dedup_and_requeue(client, ingest_headers, queue, archive, db_session):
    gz_name = PRICE_NAME.removesuffix(".xml") + ".gz"
    first = _post(client, ingest_headers, gz_name, gzip.compress(XML))
    assert first.json() == {"file_name": PRICE_NAME, "status": "queued"}
    stored = (archive / "SHUFERSAL" / "2026-11-29" / f"{PRICE_NAME}.gz").read_bytes()

    # Same content again while still queued: re-pushed (heals a lost queue entry).
    again = _post(client, ingest_headers, PRICE_NAME, XML)
    assert again.json()["status"] == "queued"
    assert _queued(queue) == [PRICE_NAME, PRICE_NAME]

    # Once the worker marked it done, the same content (raw or gzip) is skipped.
    row = _row(db_session, PRICE_NAME)
    row.status = "done"
    db_session.commit()
    archived = archive / "SHUFERSAL" / "2026-11-29" / f"{PRICE_NAME}.gz"
    archived.write_bytes(stored)
    for name, content in [(PRICE_NAME, XML), (gz_name, gzip.compress(XML, mtime=1))]:
        resp = _post(client, ingest_headers, name, content)
        assert resp.status_code == 200
        assert resp.json() == {"file_name": PRICE_NAME, "status": "skipped"}
    assert _queued(queue) == [PRICE_NAME, PRICE_NAME]
    assert _row(db_session, PRICE_NAME).status == "done"
    assert archived.read_bytes() == stored

    # New content under the same name is queued again and replaces the archive.
    changed = XML.replace("חלב".encode(), "לחם".encode())
    resp = _post(client, ingest_headers, PRICE_NAME, changed)
    assert resp.json()["status"] == "queued"
    row = _row(db_session, PRICE_NAME)
    assert row.status == "queued"
    assert row.sha256 == hashlib.sha256(changed).hexdigest()
    assert gzip.decompress(archived.read_bytes()) == changed
    assert _queued(queue) == [PRICE_NAME] * 3


def test_upload_failed_row_is_retried(
    client, ingest_headers, queue, archive, db_session
):
    _post(client, ingest_headers, PRICE_NAME, XML)
    row = _row(db_session, PRICE_NAME)
    row.status = "failed"
    row.error = "parse error"
    db_session.commit()
    resp = _post(client, ingest_headers, PRICE_NAME, XML)
    assert resp.json()["status"] == "queued"
    row = _row(db_session, PRICE_NAME)
    assert row.status == "queued"
    assert row.error is None


def test_upload_real_fixture(client, ingest_headers, queue, archive, db_session):
    fixtures = sorted((FIXTURES / "YaynotBitanAndCarrefour").glob("Stores*"))
    if not fixtures:
        pytest.skip("Carrefour Stores fixture not present")
    source = fixtures[-1]
    content = source.read_bytes()
    resp = _post(
        client, ingest_headers, source.name, content, slug="YAYNO_BITAN_AND_CARREFOUR"
    )
    assert resp.status_code == 200, resp.text
    canonical = resp.json()["file_name"]
    assert canonical.endswith(".xml")
    row = _row(db_session, canonical)
    assert row.kind == "stores"
    assert row.store_code is None
    archived = list((archive / "YAYNO_BITAN_AND_CARREFOUR").rglob(f"{canonical}.gz"))
    assert len(archived) == 1
    raw = content if not content.startswith(b"\x1f\x8b") else gzip.decompress(content)
    assert gzip.decompress(archived[0].read_bytes()) == raw
    assert row.sha256 == hashlib.sha256(raw).hexdigest()


def test_upload_without_name_date_uses_received_date(
    client, ingest_headers, queue, archive, db_session
):
    name = "Promo7290027600007-001-036.xml"
    resp = _post(client, ingest_headers, name, XML)
    assert resp.status_code == 200, resp.text
    today = datetime.now(IL).date().isoformat()
    assert (archive / "SHUFERSAL" / today / f"{name}.gz").is_file()
    assert _row(db_session, name).file_ts is None


def test_upload_multi_member_gzip(client, ingest_headers, queue, archive, db_session):
    content = gzip.compress(XML[:40]) + gzip.compress(XML[40:]) + bytes(8)
    resp = _post(client, ingest_headers, PRICE_NAME + ".gz", content)
    assert resp.status_code == 200, resp.text
    assert _row(db_session, PRICE_NAME).sha256 == hashlib.sha256(XML).hexdigest()


@pytest.mark.parametrize(
    ("headers", "detail"),
    [
        ({}, "missing bearer token"),
        ({"Authorization": "Bearer wrong"}, "invalid ingest token"),
    ],
)
def test_upload_auth(client, queue, archive, headers, detail) -> None:
    resp = _post(client, headers, PRICE_NAME, XML)
    assert resp.status_code == 401
    assert resp.json() == {"detail": detail}
    assert _queued(queue) == []
    assert not archive.exists()


def test_upload_device_token_is_not_ingest_token(
    client, auth_headers, queue, archive
) -> None:
    assert _post(client, auth_headers, PRICE_NAME, XML).status_code == 401


def test_upload_disabled_when_token_unset(
    client, ingest_headers, queue, archive, monkeypatch
) -> None:
    monkeypatch.setattr(settings, "ingest_token", "")
    resp = _post(client, ingest_headers, PRICE_NAME, XML)
    assert resp.status_code == 401
    assert resp.json() == {"detail": "ingest is disabled"}
    assert _queued(queue) == []


@pytest.mark.parametrize(
    ("slug", "name", "content", "status_code"),
    [
        ("NOT_A_CHAIN", PRICE_NAME, XML, 422),
        ("SHUFERSAL", "../../etc/passwd", XML, 422),
        ("SHUFERSAL", "..\\" + PRICE_NAME, XML, 422),
        ("SHUFERSAL", "notes.txt", XML, 422),
        ("SHUFERSAL", PRICE_NAME, b"", 422),
        ("SHUFERSAL", PRICE_NAME, b"   \n  ", 422),
        ("SHUFERSAL", PRICE_NAME, b"hello, this is not xml", 422),
        ("SHUFERSAL", PRICE_NAME + ".gz", b"\x1f\x8b\x08\x00garbage-garbage", 422),
        ("SHUFERSAL", PRICE_NAME + ".gz", gzip.compress(XML)[:-12], 422),
        ("SHUFERSAL", PRICE_NAME + ".gz", gzip.compress(b"plain text"), 422),
    ],
)
def test_upload_rejects(
    client, ingest_headers, queue, archive, db_session, slug, name, content, status_code
) -> None:
    resp = _post(client, ingest_headers, name, content, slug=slug)
    assert resp.status_code == status_code, resp.text
    assert isinstance(resp.json()["detail"], str)
    assert _queued(queue) == []
    assert db_session.execute(select(IngestedFile)).first() is None
    if archive.exists():
        assert not [p for p in archive.rglob("*") if p.is_file()]


def test_upload_size_limit(
    client, ingest_headers, queue, archive, db_session, monkeypatch
) -> None:
    monkeypatch.setattr(ingest, "MAX_UPLOAD_BYTES", 1000)
    resp = _post(client, ingest_headers, PRICE_NAME, XML + b" " * 2000)
    assert resp.status_code == 413
    assert _queued(queue) == []
    assert db_session.execute(select(IngestedFile)).first() is None


def test_upload_body_limit_is_enforced_by_the_route(client, ingest_headers) -> None:
    route = next(r for r in ingest.router.routes if r.path == "/ingest/files")
    assert (
        route.max_body_size == ingest.MAX_UPLOAD_BYTES + ingest.MULTIPART_OVERHEAD_BYTES
    )


def test_upload_queue_down_marks_failed(
    client, ingest_headers, archive, db_session
) -> None:
    from app.main import app

    class DownRedis:
        def rpush(self, *args, **kwargs):
            raise RedisConnectionError("connection refused")

    app.dependency_overrides[ingest.get_redis] = lambda: DownRedis()
    try:
        resp = _post(client, ingest_headers, PRICE_NAME, XML)
    finally:
        app.dependency_overrides.pop(ingest.get_redis, None)
    assert resp.status_code == 503
    assert resp.json() == {"detail": "ingest queue is unavailable"}
    row = _row(db_session, PRICE_NAME)
    assert row.status == "failed"
    assert row.error.startswith("enqueue failed")
    # The archive is kept; the next upload of the same file re-queues it.
    assert (archive / "SHUFERSAL" / "2026-11-29" / f"{PRICE_NAME}.gz").is_file()


@pytest.mark.parametrize(
    ("headers", "token", "detail"),
    [
        ({}, None, "missing bearer token"),
        ({"Authorization": "Basic abc"}, None, "missing bearer token"),
        ({"Authorization": "Bearer wrong"}, None, "invalid ingest token"),
        ({"Authorization": "Bearer anything"}, "", "ingest is disabled"),
    ],
)
def test_upload_rejected_before_the_body_is_read(
    client, queue, archive, monkeypatch, headers, token, detail
) -> None:
    """A bad token gets 401 before FastAPI parses (and spools to disk) the multipart body."""
    from starlette.formparsers import MultiPartParser

    if token is not None:
        monkeypatch.setattr(settings, "ingest_token", token)
    parsed: list[object] = []
    real_parse = MultiPartParser.parse

    async def spy(self):  # type: ignore[no-untyped-def]
        parsed.append(self)
        return await real_parse(self)

    monkeypatch.setattr(MultiPartParser, "parse", spy)
    # Below and above the app-wide 1 MiB body cap: always the JSON 401, never a 413.
    for padding in (512 * 1024, 2 * 1024 * 1024):
        resp = _post(client, headers, PRICE_NAME, XML + b" " * padding)
        assert resp.status_code == 401, padding
        assert resp.json() == {"detail": detail}
        assert resp.headers["www-authenticate"] == "Bearer"
    assert parsed == []
    assert _queued(queue) == []
    assert not archive.exists()


def test_upload_with_token_still_parses_the_body(
    client, ingest_headers, queue, archive, monkeypatch
) -> None:
    from starlette.formparsers import MultiPartParser

    parsed: list[object] = []
    real_parse = MultiPartParser.parse

    async def spy(self):  # type: ignore[no-untyped-def]
        parsed.append(self)
        return await real_parse(self)

    monkeypatch.setattr(MultiPartParser, "parse", spy)
    assert _post(client, ingest_headers, PRICE_NAME, XML).status_code == 200
    assert len(parsed) == 1


def test_upload_decompressed_size_limit(
    client, ingest_headers, queue, archive, db_session, monkeypatch
) -> None:
    """A small gzip that inflates past MAX_XML_BYTES (gzip bomb) is refused with 413."""
    monkeypatch.setattr(ingest, "MAX_XML_BYTES", 4096)
    bomb = gzip.compress(XML + b" " * 100_000)
    assert len(bomb) < 4096
    resp = _post(client, ingest_headers, PRICE_NAME + ".gz", bomb)
    assert resp.status_code == 413
    assert resp.json() == {"detail": "decompressed file exceeds 4096 bytes"}
    assert _queued(queue) == []
    assert db_session.execute(select(IngestedFile)).first() is None
    if archive.exists():
        assert not [p for p in archive.rglob("*") if p.is_file()]


def test_max_xml_bytes_fits_the_parser_worker() -> None:
    # The worker holds the whole decompressed file plus its lxml tree in memory.
    assert ingest.MAX_XML_BYTES <= 512 * 1024 * 1024
