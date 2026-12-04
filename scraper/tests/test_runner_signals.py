"""``loop``'s SIGTERM handler must not keep forked pool workers alive (they inherit it)."""

from __future__ import annotations

import os
import signal
import threading

import pytest

from scraper.runner import run


def test_main_process_sets_stop() -> None:
    stop = threading.Event()
    run.make_stop_handler(stop, os.getpid())(signal.SIGTERM, None)
    assert stop.is_set()


def test_other_process_dies_with_the_default_action(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    calls: list[tuple[str, int, object]] = []
    monkeypatch.setattr(run.signal, "signal", lambda sig, action: calls.append(("signal", sig, action)))
    monkeypatch.setattr(run.os, "kill", lambda pid, sig: calls.append(("kill", pid, sig)))
    run.make_stop_handler(stop, main_pid=os.getpid() + 1)(signal.SIGTERM, None)  # "we are a forked worker"
    assert not stop.is_set()
    assert calls == [("signal", signal.SIGTERM, signal.SIG_DFL), ("kill", os.getpid(), signal.SIGTERM)]


@pytest.mark.skipif(not hasattr(os, "fork"), reason="POSIX only")
def test_forked_pool_worker_terminates() -> None:
    import multiprocessing

    stop = threading.Event()
    old = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    try:
        run.install_stop_handlers(stop)
        ctx = multiprocessing.get_context("fork")
        pool = ctx.Pool(2)
        pool.map(abs, [1, 2])
        pool.terminate()
        done = threading.Event()
        t = threading.Thread(target=lambda: (pool.join(), done.set()), daemon=True)
        t.start()
        assert done.wait(15), "pool.join() hung: a worker survived SIGTERM"
        assert not stop.is_set()
    finally:
        for s, h in old.items():
            signal.signal(s, h)
