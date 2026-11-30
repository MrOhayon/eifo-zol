"""Scraper runner: downloads price-transparency files, archives them, hands them to a sink.

Modules:
    run      CLI (``once`` / ``loop`` / ``deliver``), library orchestration, local sink.
    archive  Raw gzip archive layout and the delivery ledger (what was sent where).
    upload   HTTPS upload of archived files to ``POST /v1/ingest/files``.

Importing this package pre-registers a handler on the upstream library's ``"Logger"``
logger. ``il_supermarket_scarper`` builds that logger at import time and, when it has no
handler yet, attaches a DEBUG stdout handler plus a ``logging.log`` file in the current
directory. With a handler already present it skips both, so library messages flow through
the standard logging tree configured by :mod:`scraper.runner.run` instead. Spawned worker
processes (Windows) import this package before the library, so the same applies there.
"""

from __future__ import annotations

import logging
import os

LIBRARY_LOGGER_NAME = "Logger"

_library_logger = logging.getLogger(LIBRARY_LOGGER_NAME)
if not _library_logger.handlers:
    _library_logger.addHandler(logging.NullHandler())
_level = logging.getLevelNamesMapping().get(
    os.environ.get("SCRAPER_LIB_LOG_LEVEL", "INFO").strip().upper(), logging.INFO
)
_library_logger.setLevel(_level)
_library_logger.propagate = True
