"""The worker must idle on an empty queue: redis-py 8 made a 5 s socket read timeout the default."""

from __future__ import annotations

from pathlib import Path

import redis

from scraper.runner.worker import Worker, WorkerConfig


def _config(tmp_path: Path) -> WorkerConfig:
    return WorkerConfig(
        database_url="postgresql+psycopg://u:p@127.0.0.1:1/x",
        raw_archive_dir=tmp_path,
        redis_url="redis://127.0.0.1:6379/0",
    )


def test_socket_read_timeout_outlasts_the_blocking_pop(tmp_path: Path) -> None:
    config = _config(tmp_path)
    worker = Worker(config, conn=object())  # type: ignore[arg-type]  # no DB needed, no connection is opened
    kwargs = worker.redis.connection_pool.connection_kwargs
    assert kwargs["socket_timeout"] is not None
    assert kwargs["socket_timeout"] > config.block_timeout


class _SlowRedis:
    def blpop(self, keys: list[str], timeout: int) -> None:
        raise redis.exceptions.TimeoutError("Timeout reading from redis:6379")


def test_socket_timeout_during_blpop_is_an_empty_pop(tmp_path: Path) -> None:
    worker = Worker(_config(tmp_path), redis_client=_SlowRedis(), conn=object())  # type: ignore[arg-type]
    assert worker.pop_batch(block=True) == []
