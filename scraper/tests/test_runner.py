"""Runner tests: archive layout, ledger, upload against a local stub server, staging
collection, status database, config. No test touches the network beyond 127.0.0.1.

``scraper.runner.run`` is imported plainly, never with ``pytest.importorskip``: when the
scraper library (or its fork under another import name) is missing, these tests must
fail loudly instead of being skipped."""

from __future__ import annotations

import gzip
import json
import pickle
import shutil
import threading
from collections.abc import Iterator
from datetime import datetime
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from scraper.parsers.common import ISRAEL_TZ, FileKind
from scraper.runner import run
from scraper.runner.archive import (
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_SKIPPED,
    Ledger,
    archive_bytes,
    archive_date,
    archive_file_name,
    archive_path,
    deliver_pending,
    gzip_bytes,
    prune_archive,
    read_archived_xml,
    sha256_hex,
    xml_file_name,
)
from scraper.runner.upload import (
    ServerUnavailableError,
    UploadAuthError,
    Uploader,
    UploadError,
    _retry_after_seconds,
)
from scraper.tests.conftest import fixture_file, fixture_files

SHUFERSAL_PRICE = "PriceFull7290027600007-001-036-20261129-030000"
XML = '<?xml version="1.0" encoding="UTF-8"?><Root><ChainID>1</ChainID><x>שלום</x></Root>'


# --------------------------------------------------------------------------------------
# Stub ingest server
# --------------------------------------------------------------------------------------


class StubIngest:
    """Scripted ``POST /v1/ingest/files``: each request pops the next response, the last
    one repeats. Every request is recorded with its parsed multipart parts."""

    def __init__(self) -> None:
        self.responses: list[tuple[int, object, dict[str, str]]] = []
        self.requests: list[dict[str, object]] = []
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # silence
                return None

            def do_POST(self) -> None:  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                ctype = self.headers.get("Content-Type", "")
                message = BytesParser(policy=HTTP).parsebytes(
                    b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body
                )
                fields: dict[str, object] = {}
                for part in message.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    fields[name] = {
                        "filename": part.get_filename(),
                        "content_type": part.get_content_type(),
                        "data": part.get_payload(decode=True),
                    }
                with stub.lock:
                    stub.requests.append(
                        {
                            "path": self.path,
                            "authorization": self.headers.get("Authorization"),
                            "fields": fields,
                        }
                    )
                    if len(stub.responses) > 1:
                        status, payload, headers = stub.responses.pop(0)
                    else:
                        status, payload, headers = stub.responses[0]
                if callable(payload):
                    payload = payload(fields)
                raw = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1/ingest/files"

    def script(self, *responses: tuple[int, object] | tuple[int, object, dict[str, str]]):
        self.responses = [(r[0], r[1], r[2] if len(r) > 2 else {}) for r in responses]


def queued(fields: dict[str, object]) -> dict[str, str]:
    name = fields["file"]["filename"]  # type: ignore[index]
    return {"file_name": name[: -len(".gz")], "status": "queued"}


@pytest.fixture()
def stub() -> Iterator[StubIngest]:
    server = StubIngest()
    server.script((200, queued))
    server.thread.start()
    try:
        yield server
    finally:
        server.server.shutdown()
        server.server.server_close()


def make_uploader(url: str, sleeps: list[float] | None = None, **kw: object) -> Uploader:
    record = sleeps if sleeps is not None else []
    return Uploader(url, "test-ingest-token", sleep=record.append, timeout=10, **kw)


# --------------------------------------------------------------------------------------
# Archive naming
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (f"{SHUFERSAL_PRICE}.gz", f"SHUFERSAL/2026-11-29/{SHUFERSAL_PRICE}.xml.gz"),
        (f"{SHUFERSAL_PRICE}.xml", f"SHUFERSAL/2026-11-29/{SHUFERSAL_PRICE}.xml.gz"),
        (SHUFERSAL_PRICE, f"SHUFERSAL/2026-11-29/{SHUFERSAL_PRICE}.xml.gz"),
        (
            "Stores7290027600007-000-20261129-020.xml",
            "SHUFERSAL/2026-11-29/Stores7290027600007-000-20261129-020.xml.gz",
        ),
        (
            "Stores7290696200003-000-20261128235959-235959.gz",
            "SHUFERSAL/2026-11-28/Stores7290696200003-000-20261128235959-235959.xml.gz",
        ),
    ],
)
def test_archive_path_layout(tmp_path: Path, name: str, expected: str) -> None:
    assert archive_path(tmp_path, "shufersal", name) == tmp_path / Path(expected)


def test_archive_date_falls_back_to_receive_date_in_israel() -> None:
    # 22:30 UTC on 2026-11-29 is already 2026-11-30 in Israel (UTC+2).
    received = datetime(2026, 11, 29, 22, 30, tzinfo=ISRAEL_TZ).astimezone(ISRAEL_TZ)
    assert archive_date("StoresNoDate.xml", received).isoformat() == "2026-11-29"
    utc_late = datetime.fromisoformat("2026-11-29T22:30:00+00:00")
    assert archive_date("StoresNoDate.xml", utc_late).isoformat() == "2026-11-30"


def test_names_and_slug_validation(tmp_path: Path) -> None:
    assert xml_file_name(f"dir/{SHUFERSAL_PRICE}.xml.gz") == f"{SHUFERSAL_PRICE}.xml"
    assert archive_file_name(SHUFERSAL_PRICE) == f"{SHUFERSAL_PRICE}.xml.gz"
    with pytest.raises(ValueError):
        archive_path(tmp_path, "../etc", SHUFERSAL_PRICE)
    with pytest.raises(ValueError):
        xml_file_name(".gz")


def test_gzip_is_deterministic_and_round_trips(tmp_path: Path) -> None:
    data = XML.encode()
    assert gzip_bytes(data) == gzip_bytes(data)
    first = archive_bytes(tmp_path, "SHUFERSAL", f"{SHUFERSAL_PRICE}.gz", data)
    blob = first.path.read_bytes()
    second = archive_bytes(tmp_path, "SHUFERSAL", f"{SHUFERSAL_PRICE}.gz", gzip.compress(data))
    assert second.path == first.path
    assert second.path.read_bytes() == blob, "gzip input is re-packed to the same bytes"
    assert first.sha256 == second.sha256 == sha256_hex(data)
    assert read_archived_xml(first.path) == data
    assert first.file_name == f"{SHUFERSAL_PRICE}.xml"
    assert first.kind is FileKind.PRICE_FULL
    assert first.upload_name == f"{SHUFERSAL_PRICE}.xml.gz"
    assert first.size == len(blob)
    assert not list(first.path.parent.glob(".*.tmp")), "no temp files left behind"


def test_archive_keeps_utf16_fixture_bytes(tmp_path: Path) -> None:
    source = fixture_file("RamiLevy", "Stores")
    raw = source.read_bytes()
    assert raw[:2] == b"\xff\xfe", "Rami Levy Stores fixture is UTF-16 LE with BOM"
    archived = archive_bytes(tmp_path, "RAMI_LEVY", source.name, raw)
    assert read_archived_xml(archived.path) == raw
    assert archived.kind is FileKind.STORES


def test_archive_rejects_empty_content(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        archive_bytes(tmp_path, "SHUFERSAL", SHUFERSAL_PRICE, b"  \n")


# --------------------------------------------------------------------------------------
# Ledger
# --------------------------------------------------------------------------------------


def _archive(tmp_path: Path, name: str, content: str = XML, slug: str = "SHUFERSAL"):
    return archive_bytes(tmp_path / "raw", slug, name, content.encode())


def test_ledger_register_states(tmp_path: Path) -> None:
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        first = _archive(tmp_path, SHUFERSAL_PRICE)
        assert ledger.register(first) is True
        assert ledger.register(first) is True, "still pending"
        assert ledger.mark_done(first.file_name, first.sha256, "upload:queued")
        assert ledger.register(first) is False, "same name + digest is not delivered again"
        entry = ledger.get(first.file_name)
        assert entry is not None and entry.status == STATUS_DONE and entry.attempts == 1

        changed = _archive(tmp_path, SHUFERSAL_PRICE, XML.replace("שלום", "שינוי"))
        assert ledger.register(changed) is True, "new content under a known name"
        entry = ledger.get(first.file_name)
        assert entry is not None
        assert (entry.status, entry.attempts, entry.sha256) == (STATUS_PENDING, 0, changed.sha256)
        assert not ledger.mark_done(first.file_name, first.sha256), "stale digest ignored"

        assert ledger.mark_failed(changed.file_name, changed.sha256, "boom")
        assert ledger.register(changed) is True, "failed rows are retried"
        assert [e.file_name for e in ledger.pending(max_attempts=1)] == []
        assert [e.file_name for e in ledger.pending(max_attempts=2)] == [changed.file_name]
        assert ledger.counts() == {STATUS_FAILED: 1}


def test_ledger_pending_order(tmp_path: Path) -> None:
    names = [
        "PromoFull7290027600007-001-036-20261129-030000",
        "PriceFull7290027600007-001-036-20261129-040000",
        "PriceFull7290027600007-001-036-20261129-030000",
        "Stores7290027600007-000-20261129-020",
        "Price7290027600007-001-036-20261129-050000",
    ]
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        for name in names:
            ledger.register(_archive(tmp_path, name))
        order = [e.file_name for e in ledger.pending()]
    assert order == [
        "Stores7290027600007-000-20261129-020.xml",
        "PriceFull7290027600007-001-036-20261129-030000.xml",
        "PriceFull7290027600007-001-036-20261129-040000.xml",
        "Price7290027600007-001-036-20261129-050000.xml",
        "PromoFull7290027600007-001-036-20261129-030000.xml",
    ]


def test_prune_archive_keeps_undelivered(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    with Ledger(tmp_path / "ledger.sqlite3") as ledger:
        old_done = _archive(tmp_path, "PriceFull7290027600007-001-001-20261101-030000")
        old_pending = _archive(tmp_path, "PriceFull7290027600007-001-002-20261101-030000")
        recent = _archive(tmp_path, "PriceFull7290027600007-001-003-20261128-030000")
        for item in (old_done, old_pending, recent):
            ledger.register(item)
        ledger.mark_done(old_done.file_name, old_done.sha256)
        ledger.mark_done(recent.file_name, recent.sha256)
        today = datetime(2026, 11, 29).date()
        assert prune_archive(raw, 0, ledger, today) == 0
        assert prune_archive(raw, 14, ledger, today) == 1
    assert not old_done.path.exists()
    assert old_pending.path.exists()
    assert recent.path.exists()


# --------------------------------------------------------------------------------------
# Upload
# --------------------------------------------------------------------------------------


def test_upload_success_sends_contract_fields(tmp_path: Path, stub: StubIngest) -> None:
    archived = _archive(tmp_path, f"{SHUFERSAL_PRICE}.gz")
    with make_uploader(stub.url) as uploader:
        result = uploader.upload(archived)
    assert (result.status, result.http_status) == ("queued", 200)
    assert result.file_name == f"{SHUFERSAL_PRICE}.xml"
    (request,) = stub.requests
    assert request["path"] == "/v1/ingest/files"
    assert request["authorization"] == "Bearer test-ingest-token"
    fields = request["fields"]
    assert fields["chain_slug"]["data"] == b"SHUFERSAL"
    assert fields["file"]["filename"] == f"{SHUFERSAL_PRICE}.xml.gz"
    assert fields["file"]["content_type"] == "application/gzip"
    assert gzip.decompress(fields["file"]["data"]) == XML.encode()


def test_upload_retries_transient_errors(tmp_path: Path, stub: StubIngest) -> None:
    stub.script(
        (503, {"detail": "busy"}),
        (429, {"detail": "slow down"}, {"Retry-After": "7"}),
        (200, {"file_name": "x.xml", "status": "skipped"}),
    )
    sleeps: list[float] = []
    with make_uploader(stub.url, sleeps, backoff_base=0.5, backoff_max=30) as uploader:
        result = uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    assert result.status == "skipped"
    assert len(stub.requests) == 3
    assert len(sleeps) == 2
    assert 0.5 <= sleeps[0] <= 0.55
    assert sleeps[1] >= 7, "Retry-After is honoured"


def test_upload_gives_up_after_max_attempts(tmp_path: Path, stub: StubIngest) -> None:
    stub.script((500, {"detail": "internal error"}))
    sleeps: list[float] = []
    with make_uploader(stub.url, sleeps, max_attempts=3) as uploader:
        with pytest.raises(UploadError, match="gave up after 3 attempts: HTTP 500"):
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    assert len(stub.requests) == 3 and len(sleeps) == 2


@pytest.mark.parametrize("status", [401, 403])
def test_upload_auth_error_is_fatal_without_retry(
    tmp_path: Path, stub: StubIngest, status: int
) -> None:
    stub.script((status, {"detail": "invalid ingest token"}))
    with make_uploader(stub.url) as uploader:
        with pytest.raises(UploadAuthError, match="invalid ingest token"):
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    assert len(stub.requests) == 1


def test_upload_client_error_not_retried(tmp_path: Path, stub: StubIngest) -> None:
    stub.script((422, {"detail": "file: not a price-transparency file name"}))
    with make_uploader(stub.url) as uploader:
        with pytest.raises(UploadError, match="HTTP 422") as info:
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    assert info.value.status_code == 422
    assert len(stub.requests) == 1


def test_upload_rejects_unexpected_body(tmp_path: Path, stub: StubIngest) -> None:
    stub.script((200, {"file_name": "x", "status": "weird"}))
    with make_uploader(stub.url) as uploader:
        with pytest.raises(UploadError, match="unexpected ingest status"):
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))


def test_upload_connection_refused_is_retried_then_fatal(tmp_path: Path) -> None:
    stub = StubIngest()
    url = stub.url
    stub.server.server_close()  # nothing listens on the port any more
    sleeps: list[float] = []
    with make_uploader(url, sleeps, max_attempts=2) as uploader:
        with pytest.raises(
            ServerUnavailableError, match="unreachable, gave up after 2 attempts: ConnectError"
        ):
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    assert len(sleeps) == 1


def test_upload_gateway_errors_are_fatal(tmp_path: Path, stub: StubIngest) -> None:
    stub.script((502, {"detail": "bad gateway"}), (503, {"detail": "down"}))
    with make_uploader(stub.url, max_attempts=2) as uploader:
        with pytest.raises(ServerUnavailableError, match="HTTP 503"):
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    stub.requests.clear()
    stub.script((503, {"detail": "down"}), (500, {"detail": "bug"}))
    with make_uploader(stub.url, max_attempts=2) as uploader:
        with pytest.raises(UploadError, match="HTTP 500") as info:
            uploader.upload(_archive(tmp_path, SHUFERSAL_PRICE))
    assert not isinstance(info.value, ServerUnavailableError)


def test_deliver_stops_when_server_is_down(tmp_path: Path) -> None:
    stub = StubIngest()
    url = stub.url
    stub.server.server_close()
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    for store in range(1, 11):
        ledger.register(
            _archive(tmp_path, f"PriceFull7290027600007-001-{store:03d}-20261129-030000")
        )
    with make_uploader(url, max_attempts=2) as uploader:
        stats = deliver_pending(ledger, uploader.deliver, concurrency=2)
    assert stats.aborted is True
    assert 1 <= stats.failed <= 2, "at most one in-flight file per worker"
    entries = ledger.pending()
    assert len(entries) == 10, "nothing is lost"
    assert sum(1 for e in entries if e.attempts == 0) >= 8, "the rest was never attempted"
    ledger.close()


def test_uploader_validates_settings() -> None:
    with pytest.raises(ValueError):
        Uploader("", "t")
    with pytest.raises(ValueError):
        Uploader("ftp://x/y", "t")
    with pytest.raises(ValueError):
        Uploader("https://x/y", "")


def test_retry_after_parsing() -> None:
    assert _retry_after_seconds("12") == 12
    assert _retry_after_seconds(None) is None
    assert _retry_after_seconds("nonsense") is None
    assert _retry_after_seconds("Wed, 21 Oct 2015 07:28:00 GMT") == 0


def test_deliver_retries_on_next_pass_and_skips_delivered(tmp_path: Path, stub: StubIngest) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    stores = _archive(tmp_path, "Stores7290027600007-000-20261129-020")
    price = _archive(tmp_path, SHUFERSAL_PRICE)
    for item in (price, stores):
        ledger.register(item)

    stub.script((500, {"detail": "down"}))
    with make_uploader(stub.url, max_attempts=1) as uploader:
        stats = deliver_pending(ledger, uploader.deliver, concurrency=2)
    assert (stats.delivered, stats.failed, stats.aborted) == (0, 2, False)
    assert {e.status for e in ledger.pending()} == {STATUS_FAILED}

    stub.requests.clear()
    stub.script((200, queued))
    with make_uploader(stub.url) as uploader:
        stats = deliver_pending(ledger, uploader.deliver, concurrency=2)
    assert (stats.delivered, stats.failed) == (2, 0)
    sent = [r["fields"]["file"]["filename"] for r in stub.requests]
    assert sent == [stores.upload_name, price.upload_name], "Stores phase before prices"
    entry = ledger.get(price.file_name)
    assert entry is not None and entry.status == STATUS_DONE and entry.detail == "upload:queued"

    stub.requests.clear()
    assert ledger.register(price) is False, "already uploaded with the same digest"
    with make_uploader(stub.url) as uploader:
        stats = deliver_pending(ledger, uploader.deliver)
    assert stats.delivered == 0 and stub.requests == []
    ledger.close()


def test_deliver_aborts_on_auth_error(tmp_path: Path, stub: StubIngest) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    for store in ("001", "002", "003"):
        ledger.register(_archive(tmp_path, f"PriceFull7290027600007-001-{store}-20261129-030000"))
    stub.script((401, {"detail": "invalid ingest token"}))
    with make_uploader(stub.url) as uploader:
        stats = deliver_pending(ledger, uploader.deliver, concurrency=1)
    assert stats.aborted is True
    assert len(stub.requests) == 1, "no further upload after 401"
    assert len(ledger.pending()) == 3, "everything stays queued for the next run"
    ledger.close()


def test_deliver_reports_missing_archive(tmp_path: Path) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite3")
    archived = _archive(tmp_path, SHUFERSAL_PRICE)
    ledger.register(archived)
    archived.path.unlink()
    stats = deliver_pending(ledger, lambda a: pytest.fail("must not deliver"))
    assert stats.missing == 1
    entry = ledger.get(archived.file_name)
    assert entry is not None and entry.status == STATUS_FAILED
    ledger.close()


# --------------------------------------------------------------------------------------
# Runner: config, regex, status DB, staging collection
# --------------------------------------------------------------------------------------


def _config(tmp_path: Path, **env: str):
    base = {
        "ENABLED_SCRAPERS": "SHUFERSAL,RAMI_LEVY,VICTORY_NEW_SOURCE,YOHANANOF",
        "RAW_ARCHIVE_DIR": str(tmp_path / "raw"),
        "SCRAPER_SINK": "local",
        "SCRAPER_LOG_FILE": "-",
    }
    base.update(env)
    return run.RunnerConfig.from_env(base, base_dir=tmp_path)


def test_config_defaults_and_validation(tmp_path: Path) -> None:
    config = _config(tmp_path)
    assert config.state_dir == (tmp_path / "raw" / "_state").resolve()
    assert config.file_types == ("STORE_FILE", "PRICE_FULL_FILE", "PROMO_FULL_FILE")
    assert config.days_back == 1 and config.limit is None
    assert config.processes == 4
    assert _config(tmp_path, SCRAPER_DAYS_BACK="all").days_back is None
    assert _config(tmp_path, ENABLED_SCRAPERS="shufersal").enabled_scrapers == ("SHUFERSAL",)
    relative = _config(tmp_path, RAW_ARCHIVE_DIR="data/raw")
    assert relative.raw_archive_dir == (tmp_path / "data" / "raw").resolve()
    with pytest.raises(run.ConfigError, match="unknown or deprecated"):
        _config(tmp_path, ENABLED_SCRAPERS="VICTORY")
    with pytest.raises(run.ConfigError, match="INGEST_TOKEN"):
        _config(tmp_path, SCRAPER_SINK="upload", UPLOAD_URL="https://x/v1/ingest/files")
    with pytest.raises(run.ConfigError, match="UPLOAD_URL"):
        _config(tmp_path, SCRAPER_SINK="upload", INGEST_TOKEN="t")
    with pytest.raises(run.ConfigError, match="file type"):
        _config(tmp_path, SCRAPER_FILE_TYPES="PRICEFULL")
    with pytest.raises(run.ConfigError, match="integer"):
        _config(tmp_path, SCRAPER_LIMIT="many")


def test_parse_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\ufeff# comment\n"
        "SCRAPER_SINK=upload\n"
        "export UPLOAD_URL = https://eifo-zol.example/v1/ingest/files  # trailing\n"
        'INGEST_TOKEN="a#b\\"c"\n'
        "RAW_ARCHIVE_DIR='E:\\data\\raw'\n"
        "EMPTY=\n"
        "not a line\n",
        encoding="utf-8",
    )
    values = run.parse_env_file(env_file)
    assert values == {
        "SCRAPER_SINK": "upload",
        "UPLOAD_URL": "https://eifo-zol.example/v1/ingest/files",
        "INGEST_TOKEN": 'a#b"c',
        "RAW_ARCHIVE_DIR": "E:\\data\\raw",
        "EMPTY": "",
    }
    target = {"SCRAPER_SINK": "local", "EMPTY": ""}
    run.load_env_file(env_file, target)
    assert target["SCRAPER_SINK"] == "local", "existing values win"
    assert target["INGEST_TOKEN"] == 'a#b"c'


def test_file_name_regex() -> None:
    import re

    today = datetime(2026, 11, 29, 1, 0, tzinfo=ISRAEL_TZ)
    pattern = re.compile(run.build_file_name_regex(1, today))
    accepted = [
        "PriceFull7290027600007-001-036-20261129-030000",
        "PromoFull7290058140886-001-001-20261128-001129.gz",
        "Stores7290803800003-000-20261127-010000.xml",
        "StoresFull7290875100001-000-202502250510",
        "Price7290875100001-009-202611291522",
    ]
    rejected = [
        "PriceFull7290027600007-001-036-20261127-030000",
        "PromoFull0000000000000-00-1-202411010501.xml",
        "PromoFull0000000000000-00-1-202611290501.xml",
    ]
    for name in accepted:
        assert pattern.search(name), name
    for name in rejected:
        assert not pattern.search(name), name
    everything = re.compile(run.build_file_name_regex(None))
    assert everything.search("PriceFull7290027600007-001-036-20201127-030000")
    assert not everything.search("PromoFull0000000000000-00-1-202611290501.xml")


def test_sqlite_status_database(tmp_path: Path) -> None:
    db = run.SqliteStatusDatabase("Shufersal", tmp_path / "status" / "SHUFERSAL.sqlite3")
    doc = {"file_name": "a.xml", "listing_hash": "h1", "content_sha256": "s", "published_at": None}
    db.insert_document("verified_downloads", doc)
    db.insert_document("events", {"status": "saw", "file_name": "a.xml"})
    db.insert_document("events", {"status": "failed", "file_name": "b.xml", "execption": "x"})
    db.insert_document(
        "events", {"status": "downloaded", "file_name": "c.xml", "error_message": "bad gzip"}
    )
    db.insert_document("global_status", {"status": "started"})  # no task id: ignored
    db.insert_document("global_status", {"status": "started", "task_id": "t1"})
    for _ in range(3):
        db.insert_document("events", {"status": "saw", "file_name": "x.xml"})
    db.insert_document("events", {"status": "downloaded", "file_name": "x.xml"})
    db.insert_document(
        "global_status",
        {"status": "estimated_size", "task_id": "t1", "completed_successfully": True},
    )
    assert db.list_documents("verified_downloads") == [doc]
    assert db.list_documents("events") == []
    assert db.find_document("verified_downloads", {"listing_hash": "h1"}) == doc
    assert db.get_last_modified() is not None
    since = datetime(2000, 1, 1, tzinfo=ISRAEL_TZ)
    assert db.failures_since(since) == [("b.xml", "x"), ("c.xml", "bad gzip")]
    (record,) = db.runs_since(since)
    assert (record.task_id, record.listed, record.downloaded, record.completed) == (
        "t1",
        3,
        1,
        True,
    )

    clone = pickle.loads(pickle.dumps(db))
    clone.insert_document("verified_downloads", {**doc, "file_name": "d.xml"})
    assert [d["file_name"] for d in db.list_documents("verified_downloads")] == ["a.xml", "d.xml"]
    clone.close()

    assert db.prune(datetime(2000, 1, 1, tzinfo=ISRAEL_TZ)) == (0, 0)
    assert db.prune(datetime(2999, 1, 1, tzinfo=ISRAEL_TZ)) == (2, 2)
    db.close()


def test_upstream_verified_downloads_reads_sqlite_rows(tmp_path: Path) -> None:
    from il_supermarket_scarper.utils.files.save_policy import SaveDecision, SavePolicy
    from il_supermarket_scarper.utils.files.verified_downloads import VerifiedDownloads

    db = run.SqliteStatusDatabase("Shufersal", tmp_path / "s.sqlite3")
    VerifiedDownloads(db).record("a.xml", "sha-1", "2026-11-29T03:00:00", SaveDecision.CREATED, "h")
    fresh = VerifiedDownloads(db)
    assert fresh.has_verified_listing("h")
    assert SavePolicy(fresh).resolve_save_decision("a.xml", "sha-1") is SaveDecision.REWROTE_SAME
    assert SavePolicy(fresh).resolve_save_decision("a.xml", "sha-2") is SaveDecision.HASH_MISMATCH
    db.close()


def test_run_lock_is_exclusive(tmp_path: Path) -> None:
    lock_path = tmp_path / "runner.lock"
    with run.RunLock(lock_path):
        with pytest.raises(run.RunLockedError):
            run.RunLock(lock_path).acquire()
    with run.RunLock(lock_path):
        pass


def _stage(config, folder: str, source: Path, name: str | None = None) -> Path:
    target_dir = config.staging_dir / folder
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / (name or source.name)
    shutil.copyfile(source, target)
    return target


def test_collect_staged_archives_and_registers(tmp_path: Path) -> None:
    config = _config(tmp_path)
    price = fixture_file("Shufersal", "PriceFull")
    promo = fixture_file("Shufersal", "PromoFull")
    _stage(config, "Shufersal", price)
    _stage(config, "Shufersal", promo)
    _stage(config, "Shufersal", fixture_file("Shufersal", "Stores"))
    victory_stores = fixture_file("VictoryNewSource", "Stores")
    _stage(config, "VictoryNewSource", victory_stores)
    # laibcatalog lists two Stores files a second apart: only the newest is delivered.
    _stage(
        config,
        "VictoryNewSource",
        victory_stores,
        "Stores7290696200003-000-20261129060059-060059.xml",
    )
    legacy = [p for p in fixture_files("Yohananof", "PromoFull") if "0000000000000" in p.name]
    _stage(config, "Yohananof", legacy[0])
    (config.staging_dir / "Shufersal" / ".partial.tmp").write_bytes(b"x")

    with Ledger(config.ledger_path) as ledger:
        stats = run.collect_staged(config, ledger)
        assert (stats.archived, stats.superseded, stats.ignored, stats.errors) == (5, 1, 1, [])
        assert stats.to_deliver == 4
        pending = [e.file_name for e in ledger.pending()]
        older = ledger.get("Stores7290696200003-000-20261129060059-060059.xml")
        assert older is not None and older.status == STATUS_SKIPPED
        assert older.detail == "superseded by Stores7290696200003-000-20261129060100-060100.xml"

        # Once delivered, the same content downloaded again is not delivered twice.
        price_entry = ledger.get(f"{price.stem}.xml")
        assert price_entry is not None
        ledger.mark_done(price_entry.file_name, price_entry.sha256)
        _stage(config, "Shufersal", price)
        again = run.collect_staged(config, ledger)
        assert (again.archived, again.unchanged, again.to_deliver) == (1, 1, 0)

    assert pending == [
        "Stores7290027600007-000-20261129-020.xml",
        "Stores7290696200003-000-20261129060100-060100.xml",
        "PriceFull7290027600007-001-036-20261129-030000.xml",
        "PromoFull7290027600007-001-036-20261129-030000.xml",
    ]
    archived_price = config.raw_archive_dir / "SHUFERSAL" / "2026-11-29" / f"{price.stem}.xml.gz"
    assert read_archived_xml(archived_price) == price.read_bytes()
    assert not any(p.is_file() for p in config.staging_dir.rglob("*") if p.name != ".partial.tmp")


def test_collect_staged_quarantines_broken_file(tmp_path: Path) -> None:
    config = _config(tmp_path)
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "PriceFull"))
    broken = config.staging_dir / "RamiLevy" / "PriceFull7290058140886-001-002-20261129-001017.gz"
    broken.write_bytes(b"\x1f\x8bnot really gzip")
    with Ledger(config.ledger_path) as ledger:
        stats = run.collect_staged(config, ledger)
    assert stats.archived == 1 and len(stats.errors) == 1
    assert not broken.exists()
    assert len(list((config.quarantine_dir / "RAMI_LEVY").iterdir())) == 1


def test_run_once_deliver_only_uploads_pending(tmp_path: Path, stub: StubIngest) -> None:
    config = _config(
        tmp_path,
        SCRAPER_SINK="upload",
        UPLOAD_URL=stub.url,
        INGEST_TOKEN="test-ingest-token",
        SCRAPER_UPLOAD_ATTEMPTS="1",
    )
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "Stores"))
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "PriceFull"))
    summary = run.run_once(config, do_scrape=False)
    assert summary.ok, summary.describe()
    assert summary.collect is not None and summary.collect.archived == 2
    assert summary.delivery is not None and summary.delivery.delivered == 2
    assert summary.pending_after == 0
    names = [r["fields"]["file"]["filename"] for r in stub.requests]
    assert names == [
        "Stores7290058140886-000-20261127-050500.xml.gz",
        "PriceFull7290058140886-001-001-20261129-001017.xml.gz",
    ]
    assert all(r["fields"]["chain_slug"]["data"] == b"RAMI_LEVY" for r in stub.requests)

    stub.requests.clear()
    again = run.run_once(config, do_scrape=False)
    assert again.ok and stub.requests == []


def test_local_sink_without_pipeline_keeps_files_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "Stores"))

    def missing() -> object:
        raise ImportError("No module named 'scraper.parsers.pipeline'")

    monkeypatch.setattr(run, "LocalPipelineSink", missing)
    summary = run.run_once(config, do_scrape=False)
    assert not summary.ok
    assert summary.delivery is not None and summary.delivery.aborted
    assert summary.pending_after == 1


def test_local_sink_uses_pipeline_and_refreshes_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from scraper.parsers import load, pipeline

    events: list[tuple[str, object]] = []

    class FakeConn:
        def close(self) -> None:
            events.append(("close", None))

    conn = FakeConn()
    monkeypatch.setattr(load, "connect", lambda *a, **k: conn)

    def process_file(path, chain_slug, *, file_name, loader, refresh):  # noqa: ANN001
        assert loader.conn is conn and refresh is False
        events.append(("process", (Path(path).name, chain_slug, file_name)))
        if "PromoFull" in file_name:
            raise pipeline.MissingPrices("store has no prices yet")
        return pipeline.FileResult(file_name=file_name, kind=None, status="done")

    def refresh_views(c) -> float:  # noqa: ANN001
        assert c is conn
        events.append(("refresh", None))
        return 0.1

    monkeypatch.setattr(pipeline, "process_file", process_file)
    monkeypatch.setattr(pipeline, "refresh_views", refresh_views)
    config = _config(tmp_path)
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "PromoFull"))
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "Stores"))
    _stage(config, "RamiLevy", fixture_file("RamiLevy", "PriceFull"))
    summary = run.run_once(config, do_scrape=False)

    assert [e[0] for e in events] == ["process", "process", "process", "refresh", "close"]
    assert [e[1][0] for e in events[:3]] == [
        "Stores7290058140886-000-20261127-050500.xml.gz",
        "PriceFull7290058140886-001-001-20261129-001017.xml.gz",
        "PromoFull7290058140886-001-001-20261129-001129.xml.gz",
    ]
    assert events[0][1][1:] == ("RAMI_LEVY", "Stores7290058140886-000-20261127-050500.xml")
    assert summary.delivery is not None
    assert (summary.delivery.delivered, summary.delivery.failed) == (2, 1)
    assert not summary.ok and summary.pending_after == 1
    with Ledger(config.ledger_path) as ledger:
        stores = ledger.get("Stores7290058140886-000-20261127-050500.xml")
        promo = ledger.get("PromoFull7290058140886-001-001-20261129-001129.xml")
    assert stores is not None and stores.detail == "local:done"
    assert promo is not None and promo.status == STATUS_FAILED
    assert promo.last_error == "MissingPrices: store has no prices yet"
