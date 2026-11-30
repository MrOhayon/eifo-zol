"""Upload archived files to the server: ``POST /v1/ingest/files`` (contracts §5).

Request: ``multipart/form-data`` with

* ``chain_slug``: the ``ScraperFactory`` name (``SHUFERSAL``),
* ``file``: the archived ``<file_stem>.xml.gz`` (deterministic gzip of the XML),

and ``Authorization: Bearer $INGEST_TOKEN``. The server answers
``{"file_name": "...", "status": "queued" | "skipped"}``; both count as delivered.

Retries: connection errors, timeouts, HTTP 408/425/429/500/502/503/504 are retried with
exponential backoff (``Retry-After`` honoured, capped). Two outcomes abort the whole pass,
because every other file would fail the same way:

* 401/403 (wrong ``INGEST_TOKEN``): :class:`UploadAuthError`.
* every attempt ended without an HTTP answer or with 502/503/504 (server or proxy down,
  no network): :class:`ServerUnavailableError`. Without this, a backlog of files would
  each wait out all its retries and the pass would outlive the scheduled task's time
  limit.

Any other failure (other 4xx, exhausted 408/425/429/500, a bad response body) fails only
that file; it stays in the ledger and is tried again on the next run.

Duplicate protection: the ledger (:class:`scraper.runner.archive.Ledger`) remembers
name + XML digest of every delivered file, so a file is uploaded again only when its
content changed.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from scraper.runner.archive import ArchivedFile, FatalDeliveryError

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
UNAVAILABLE_STATUS = frozenset({502, 503, 504})
AUTH_STATUS = frozenset({401, 403})
ACCEPTED_RESULT = frozenset({"queued", "skipped"})
USER_AGENT = "eifozol-scraper-runner/0.1"


class UploadError(Exception):
    """The server did not accept the file (after retries, or not retryable)."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class UploadAuthError(FatalDeliveryError):
    """The server rejected ``INGEST_TOKEN`` (401/403); no further upload can succeed."""


class ServerUnavailableError(FatalDeliveryError):
    """No attempt reached a working server (network error, timeout, 502/503/504)."""


@dataclass(frozen=True, slots=True)
class UploadResult:
    file_name: str
    status: str
    http_status: int


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        text = response.text.strip()
        return text[:300] if text else response.reason_phrase
    if isinstance(body, dict) and "detail" in body:
        return str(body["detail"])[:300]
    return str(body)[:300]


class Uploader:
    """Uploads one archived file per :meth:`upload` call. Thread-safe (shared client)."""

    def __init__(
        self,
        url: str,
        token: str,
        *,
        timeout: float = 120.0,
        max_attempts: int = 5,
        backoff_base: float = 2.0,
        backoff_max: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        client: httpx.Client | None = None,
        verify: bool | str = True,
    ) -> None:
        if not url:
            raise ValueError("UPLOAD_URL is empty")
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError(f"UPLOAD_URL must be an http(s) URL: {url!r}")
        if not token:
            raise ValueError("INGEST_TOKEN is empty")
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self.url = url
        self.max_attempts = max_attempts
        self.backoff_base = backoff_base
        self.backoff_max = backoff_max
        self._sleep = sleep
        self._owns_client = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=min(30.0, timeout)),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=False,
            verify=verify,
        )
        self._auth = {"Authorization": f"Bearer {token}"}

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Uploader:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _backoff(self, attempt: int, retry_after: float | None) -> float:
        delay = min(self.backoff_max, self.backoff_base * (2 ** (attempt - 1)))
        delay += random.uniform(0, delay * 0.1)
        if retry_after is not None:
            delay = max(delay, min(retry_after, self.backoff_max))
        return delay

    def _post(self, archived: ArchivedFile) -> httpx.Response:
        with archived.path.open("rb") as fh:
            return self._client.post(
                self.url,
                headers=self._auth,
                data={"chain_slug": archived.chain_slug},
                files={"file": (archived.upload_name, fh, "application/gzip")},
            )

    def upload(self, archived: ArchivedFile) -> UploadResult:
        last_error = "no attempt made"
        status: int | None = None
        unavailable = True
        for attempt in range(1, self.max_attempts + 1):
            retry_after: float | None = None
            try:
                response = self._post(archived)
            except (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                status = None
            else:
                status = response.status_code
                if 200 <= status < 300:
                    return self._accepted(archived, response)
                detail = _error_detail(response)
                if status in AUTH_STATUS:
                    raise UploadAuthError(f"HTTP {status} from ingest endpoint: {detail}")
                last_error = f"HTTP {status}: {detail}"
                if status not in UNAVAILABLE_STATUS:
                    unavailable = False
                if status not in RETRYABLE_STATUS:
                    raise UploadError(last_error, status)
                retry_after = _retry_after_seconds(response.headers.get("Retry-After"))
            if attempt < self.max_attempts:
                delay = self._backoff(attempt, retry_after)
                log.warning(
                    "upload %s attempt %d/%d failed (%s); retrying in %.1fs",
                    archived.upload_name,
                    attempt,
                    self.max_attempts,
                    last_error,
                    delay,
                )
                self._sleep(delay)
        message = f"gave up after {self.max_attempts} attempts: {last_error}"
        if unavailable:
            raise ServerUnavailableError(f"ingest server unreachable, {message}")
        raise UploadError(message, status)

    @staticmethod
    def _accepted(archived: ArchivedFile, response: httpx.Response) -> UploadResult:
        try:
            body = response.json()
        except ValueError as exc:
            raise UploadError(
                f"HTTP {response.status_code} with a non-JSON body", response.status_code
            ) from exc
        if not isinstance(body, dict):
            raise UploadError(f"unexpected response body: {body!r}", response.status_code)
        result = body.get("status")
        if result not in ACCEPTED_RESULT:
            raise UploadError(f"unexpected ingest status: {result!r}", response.status_code)
        return UploadResult(
            file_name=str(body.get("file_name") or archived.file_name),
            status=str(result),
            http_status=response.status_code,
        )

    def deliver(self, archived: ArchivedFile) -> str:
        """:data:`scraper.runner.archive.DeliverFn` adapter: returns the server status."""
        result = self.upload(archived)
        return f"upload:{result.status}"
