"""File selection of ``scraper.tools.reload_latest`` (no database: files are never opened)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from scraper.tools import reload_latest as rl


def _touch(root: Path, chain: str, day: str, name: str) -> Path:
    path = root / chain / day / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_latest_price_and_promo_per_store_within_the_look_back(tmp_path: Path) -> None:
    c = "SHUFERSAL"
    _touch(tmp_path, c, "2026-12-01", "PriceFull7290027600007-001-005-20261201-030000.xml.gz")
    old = _touch(tmp_path, c, "2026-12-03", "PriceFull7290027600007-001-001-20261203-030000.xml.gz")
    new = _touch(tmp_path, c, "2026-12-04", "PriceFull7290027600007-001-001-20261204-030000.xml.gz")
    later_same_day = _touch(
        tmp_path, c, "2026-12-04", "PriceFull7290027600007-001-001-20261204-090000.xml.gz"
    )
    promo = _touch(
        tmp_path, c, "2026-12-04", "PromoFull7290027600007-001-001-20261204-030500.xml.gz"
    )
    # store 002 has only yesterday's files: the look-back still finds them
    p2 = _touch(tmp_path, c, "2026-12-03", "PriceFull7290027600007-001-002-20261203-030000.xml.gz")
    s_old = _touch(tmp_path, c, "2026-12-03", "Stores7290027600007-000-20261203-020.xml.gz")
    s_new = _touch(tmp_path, c, "2026-12-04", "Stores7290027600007-000-20261204-020.xml.gz")
    (tmp_path / c / "notes").mkdir()

    sel = rl.select_chain(tmp_path, c, days=2)

    assert sel.days == ["2026-12-04", "2026-12-03"]
    assert sel.stores_files == [s_new]
    by_store = {s.store_code: s for s in sel.stores}
    assert set(by_store) == {"001", "002"}  # 005 is outside the two-day window
    assert by_store["001"].price_full == later_same_day
    assert by_store["001"].promo_full == promo
    assert by_store["002"].price_full == p2 and by_store["002"].promo_full is None
    assert not {old, new} & {s.price_full for s in sel.stores}
    assert s_old not in sel.stores_files


def test_look_back_counts_from_the_newest_folder_or_an_anchor(tmp_path: Path) -> None:
    c = "YOHANANOF"
    for day in ("2026-11-30", "2026-12-01", "2026-12-02"):
        _touch(
            tmp_path, c, day, f"PriceFull7290803800003-001-001-{day.replace('-', '')}-010000.xml.gz"
        )
    assert [p.name for p in rl.date_folders(tmp_path / c, 1)] == ["2026-12-02"]
    assert [p.name for p in rl.date_folders(tmp_path / c, 3)] == [
        "2026-12-02",
        "2026-12-01",
        "2026-11-30",
    ]
    assert [p.name for p in rl.date_folders(tmp_path / c, 2, anchor=date(2026, 12, 1))] == [
        "2026-12-01",
        "2026-11-30",
    ]
    sel = rl.select_chain(tmp_path, c, days=5)
    assert [s.price_full.parent.name for s in sel.stores] == ["2026-12-02"]


def test_promo_without_price_deltas_and_placeholders_are_left_out(tmp_path: Path) -> None:
    c = "YOHANANOF"
    d = "2026-12-04"
    price = _touch(tmp_path, c, d, "PriceFull7290803800003-001-010-20261204-010000.xml.gz")
    promo = _touch(tmp_path, c, d, "PromoFull7290803800003-001-010-20261204-010500.xml.gz")
    # the stale legacy file is newer by name time but must never win
    _touch(tmp_path, c, d, "PromoFull0000000000000-00-10-202612041200.xml.gz")
    _touch(tmp_path, c, d, "PromoFull7290803800003-001-011-20261204-010500.xml.gz")
    _touch(tmp_path, c, d, "Price7290803800003-001-010-20261204-020000.xml.gz")
    _touch(tmp_path, c, d, "Promo7290803800003-001-010-20261204-020000.xml.gz")
    _touch(tmp_path, c, d, "PriceFull7290803800003-001-010-20261204-010000.xml")  # not archived

    sel = rl.select_chain(tmp_path, c, days=2)

    assert [(s.store_code, s.price_full, s.promo_full) for s in sel.stores] == [
        ("010", price, promo)
    ]
    assert sel.promo_without_price == 1
    assert sel.ignored == 3


def test_stores_are_keyed_by_chain_code_and_file_name_store(tmp_path: Path) -> None:
    """Two chain codes can share a folder; Rami Levy's lowercase short names are the same
    store as the long form."""
    c = "RAMI_LEVY"
    d = "2026-12-04"
    long_form = _touch(tmp_path, c, d, "PriceFull7290058140886-001-039-20261204-030000.xml.gz")
    short_form = _touch(tmp_path, c, d, "pricefull7290058140886-039-202612040526.xml.gz")
    other_chain = _touch(tmp_path, c, d, "PriceFull7290000000001-001-039-20261204-040000.xml.gz")
    s1 = _touch(tmp_path, c, d, "Stores7290058140886-000-20261204-050500.xml.gz")
    s2 = _touch(tmp_path, c, d, "Stores7290000000001-000-20261204-050500.xml.gz")

    sel = rl.select_chain(tmp_path, c, days=1)

    assert sorted(s.price_full for s in sel.stores) == sorted([short_form, other_chain])
    assert long_form not in [s.price_full for s in sel.stores]
    assert sorted(sel.stores_files) == sorted([s1, s2])


def test_chains_and_task_interleaving(tmp_path: Path) -> None:
    for chain, code in (("SHUFERSAL", "7290027600007"), ("VICTORY_NEW_SOURCE", "7290696200003")):
        for store in ("001", "002", "003"):
            _touch(
                tmp_path, chain, "2026-12-04", f"PriceFull{code}-001-{store}-20261204-030000.xml.gz"
            )
            _touch(
                tmp_path, chain, "2026-12-04", f"PromoFull{code}-001-{store}-20261204-030500.xml.gz"
            )
    (tmp_path / "_state").mkdir()

    assert rl.chains_from(None, tmp_path) == ["SHUFERSAL", "VICTORY_NEW_SOURCE"]
    assert rl.chains_from(" shufersal, ,SHUFERSAL", tmp_path) == ["SHUFERSAL"]

    sels = rl.select_all(tmp_path, ["SHUFERSAL", "VICTORY_NEW_SOURCE"], days=2)
    tasks = rl.interleave(sels, 4)
    flat = [item for task in tasks for item in task]
    assert len(flat) == 12
    for task in tasks:
        for i in range(0, len(task), 2):
            price, promo = task[i][0].name, task[i + 1][0].name
            assert price.startswith("PriceFull") and promo.startswith("PromoFull")
            assert price.split("-")[2] == promo.split("-")[2]
    # chains alternate, so the first tasks hold stores of both chains
    assert {slug for _, slug in tasks[0] + tasks[1]} == {"SHUFERSAL", "VICTORY_NEW_SOURCE"}


def test_dry_run_prints_and_never_connects(tmp_path: Path, capsys, monkeypatch) -> None:  # noqa: ANN001
    _touch(
        tmp_path, "SHUFERSAL", "2026-12-04", "PriceFull7290027600007-001-001-20261204-030000.xml.gz"
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql://invalid.invalid:1/none")

    assert rl.main(["--root", str(tmp_path), "--chains", "SHUFERSAL"]) == 0

    out = capsys.readouterr().out
    assert "SHUFERSAL: days [2026-12-04]; Stores 0, PriceFull 1, PromoFull 0" in out
    assert "dry run: 1 files would be loaded" in out
