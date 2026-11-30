"""backend/requirements*.lock must stay in sync with the two pyproject files."""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "lock_deps.py"


def _load():
    spec = importlib.util.spec_from_file_location("lock_deps", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_locks_match_pyprojects(capsys) -> None:
    assert _load().check() == 0, capsys.readouterr().err


def test_check_rejects_out_of_range_and_missing_pins(tmp_path, monkeypatch, capsys):
    lock_deps = _load()
    runtime = lock_deps.RUNTIME_LOCK.read_text(encoding="utf-8")
    dev = lock_deps.DEV_LOCK.read_text(encoding="utf-8")
    bad_runtime = tmp_path / "requirements.lock"
    bad_dev = tmp_path / "requirements-dev.lock"
    bad_runtime.write_text(
        runtime.replace("fastapi==0.165.0", "fastapi==0.100.0") + "lxml>=5\n",
        encoding="utf-8",
    )
    # A transitive dependency of an installed, pinned package goes missing.
    bad_dev.write_text(
        "\n".join(
            line for line in dev.splitlines() if not line.startswith("annotated-doc==")
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(lock_deps, "RUNTIME_LOCK", bad_runtime)
    monkeypatch.setattr(lock_deps, "DEV_LOCK", bad_dev)
    assert lock_deps.check() == 1
    err = capsys.readouterr().err
    assert "fastapi==0.100.0 does not satisfy fastapi>=0.165" in err
    assert "not an exact pin: 'lxml>=5'" in err
    assert "fastapi: requirements.lock has 0.100.0" in err
    assert "requirements-dev.lock: annotated-doc" in err
