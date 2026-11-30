"""Pinned dependency locks for the server image and CI.

The image (backend/Dockerfile) installs ``backend/requirements.lock`` and the CI test job
installs ``backend/requirements-dev.lock``, so a ``docker compose build`` never pulls a
dependency version CI did not test. The ``[project].dependencies`` of backend/pyproject.toml
and scraper/pyproject.toml stay the source of the allowed ranges; the locks pin one exact
version of every package (transitive ones included) inside those ranges.

    python backend/scripts/lock_deps.py --check
        Any OS, stdlib + ``packaging``. Fails when a pyproject requirement is not pinned in a
        lock or the pin is outside its range (someone changed a pyproject without re-locking),
        or when a lock line is not an exact ``name==version`` pin. CI runs it.

    python backend/scripts/lock_deps.py [--constraints FILE] [--upgrade]
        Re-resolves both locks with pip (``pip install --dry-run --report``) for the image's
        platform: CPython 3.12, manylinux x86_64, wheels only. Must run on Linux, because pip
        evaluates environment markers for the host it runs on (on Windows it would drop
        ``uvloop`` and add ``colorama``). With Docker:

            docker run --rm -v "$PWD":/src -w /src python:3.12-slim-bookworm \\
                sh -c "pip install -q packaging && python backend/scripts/lock_deps.py"

        By default the current locks are passed to pip as constraints, so only new or
        changed requirements move. ``--upgrade`` drops them and takes the newest versions
        the pyproject ranges allow. ``--constraints FILE`` adds more constraints (for example
        a ``pip freeze`` of a venv whose test run passed).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

REPO = Path(__file__).resolve().parents[2]
PYPROJECTS = (REPO / "backend" / "pyproject.toml", REPO / "scraper" / "pyproject.toml")
RUNTIME_LOCK = REPO / "backend" / "requirements.lock"
DEV_LOCK = REPO / "backend" / "requirements-dev.lock"
# Test-only packages CI installs on top of the dev extras.
CI_EXTRA = ("pytest-asyncio",)
PLATFORM_ARGS = (
    "--platform", "manylinux_2_28_x86_64",
    "--platform", "manylinux_2_17_x86_64",
    "--platform", "manylinux2014_x86_64",
    "--implementation", "cp",
    "--python-version", "3.12",
    "--abi", "cp312",
    "--only-binary=:all:",
)  # fmt: skip

# Markers are evaluated for the image's platform, not the host the check runs on.
LINUX_ENV = {
    "sys_platform": "linux",
    "platform_system": "Linux",
    "os_name": "posix",
    "platform_machine": "x86_64",
    "platform_python_implementation": "CPython",
    "implementation_name": "cpython",
}
# Linux-only wheels get a marker, so the dev lock still installs in the Windows dev venv.
PIN_MARKERS = {"uvloop": 'sys_platform != "win32"'}

_PIN = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[^\s;]+)\s*(?:;\s*(?P<marker>.+))?$"
)


def requirements(dev: bool) -> list[Requirement]:
    reqs: list[Requirement] = []
    for path in PYPROJECTS:
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        reqs.extend(Requirement(r) for r in project["dependencies"])
        if dev:
            reqs.extend(
                Requirement(r)
                for r in project.get("optional-dependencies", {}).get("dev", [])
            )
    if dev:
        reqs.extend(Requirement(r) for r in CI_EXTRA)
    return reqs


def read_lock(path: Path) -> tuple[dict[str, str], list[str]]:
    """``({canonical name: version}, [problems])`` of a lock file."""
    pins: dict[str, str] = {}
    problems: list[str] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = _PIN.match(line)
        if not match:
            problems.append(f"{path.name}:{number}: not an exact pin: {raw.strip()!r}")
            continue
        name = canonicalize_name(match["name"])
        if name in pins:
            problems.append(f"{path.name}:{number}: {name} pinned twice")
        pins[name] = match["version"]
    return pins, problems


def closure_problems(
    lock_name: str, pins: dict[str, str], roots: list[Requirement]
) -> list[str]:
    """Requirements of pinned packages that the lock does not pin (Linux markers).

    Uses the metadata of the packages installed in the running interpreter, so it only
    sees packages installed at their pinned version (CI installs the dev lock first). Extras
    are followed from the roots (``uvicorn[standard]`` -> ``uvloop`` on Linux).
    """
    problems: list[str] = []
    seen: set[tuple[str, frozenset[str]]] = set()
    queue = [(r, "pyproject") for r in roots]
    while queue:
        req, parent = queue.pop()
        if req.marker is not None and not req.marker.evaluate(
            {**LINUX_ENV, "extra": ""}
        ):
            continue
        name = canonicalize_name(req.name)
        key = (name, frozenset(req.extras))
        if key in seen:
            continue
        seen.add(key)
        if name not in pins:
            problems.append(f"{lock_name}: {req} (needed by {parent}) is not pinned")
            continue
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        if (
            canonicalize_name(dist.metadata["Name"]) != name
            or dist.version != pins[name]
        ):
            continue
        for raw in dist.requires or []:
            child = Requirement(raw)
            if child.marker is not None and not any(
                child.marker.evaluate({**LINUX_ENV, "extra": e})
                for e in (*req.extras, "")
            ):
                continue
            child.marker = None
            queue.append((child, f"{name}=={pins[name]}"))
    return problems


def check() -> int:
    problems: list[str] = []
    for path, dev in ((RUNTIME_LOCK, False), (DEV_LOCK, True)):
        if not path.is_file():
            problems.append(f"{path.relative_to(REPO)} is missing")
            continue
        pins, lock_problems = read_lock(path)
        problems.extend(lock_problems)
        for req in requirements(dev):
            name = canonicalize_name(req.name)
            version = pins.get(name)
            # A missing pin is reported by closure_problems below.
            if version is not None and not req.specifier.contains(
                version, prereleases=True
            ):
                problems.append(
                    f"{path.name}: {name}=={version} does not satisfy {req}"
                )
        problems.extend(closure_problems(path.name, pins, requirements(dev)))
    runtime, _ = read_lock(RUNTIME_LOCK) if RUNTIME_LOCK.is_file() else ({}, [])
    dev_pins, _ = read_lock(DEV_LOCK) if DEV_LOCK.is_file() else ({}, [])
    for name, version in runtime.items():
        if dev_pins.get(name) not in (None, version):
            problems.append(
                f"{name}: requirements.lock has {version}, requirements-dev.lock has "
                f"{dev_pins[name]} (the image and CI must test the same version)"
            )
        if name not in dev_pins:
            problems.append(
                f"{name} is in requirements.lock but not in requirements-dev.lock"
            )
    for problem in problems:
        print(f"lock check: {problem}", file=sys.stderr)
    if not problems:
        print(f"lock check: ok ({len(runtime)} runtime pins, {len(dev_pins)} dev pins)")
    return 1 if problems else 0


def resolve(dev: bool, constraints: list[Path]) -> dict[str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        req_file = Path(tmp) / "requirements.in"
        req_file.write_text(
            "\n".join(str(r) for r in requirements(dev)) + "\n", encoding="utf-8"
        )
        report = Path(tmp) / "report.json"
        cmd = [
            sys.executable, "-m", "pip", "install", "--dry-run", "--ignore-installed",
            "--quiet", "--report", str(report), *PLATFORM_ARGS, "-r", str(req_file),
        ]  # fmt: skip
        for path in constraints:
            cmd += ["-c", str(path)]
        subprocess.run(cmd, check=True)
        data = json.loads(report.read_text(encoding="utf-8"))
    return {
        item["metadata"]["name"]: item["metadata"]["version"]
        for item in data["install"]
    }


def write_lock(path: Path, pins: dict[str, str], title: str) -> None:
    lines = [
        f"# {title}",
        "# Generated by backend/scripts/lock_deps.py (CPython 3.12, manylinux x86_64). Do not edit",
        "# by hand; change backend/ or scraper/pyproject.toml and re-run the script.",
    ]
    for name in sorted(pins, key=canonicalize_name):
        marker = PIN_MARKERS.get(canonicalize_name(name))
        lines.append(f"{name}=={pins[name]}" + (f" ; {marker}" if marker else ""))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path.relative_to(REPO)} ({len(pins)} pins)")


def lock(extra_constraints: list[Path], upgrade: bool) -> int:
    if not sys.platform.startswith("linux"):
        print(
            "lock_deps.py must run on Linux (pip evaluates markers for the host); "
            "see the module docstring for the docker command",
            file=sys.stderr,
        )
        return 2
    constraints = list(extra_constraints)
    if not upgrade:
        constraints += [p for p in (DEV_LOCK,) if p.is_file()]
    dev = resolve(True, constraints)
    # The runtime lock is resolved with the dev pins as constraints, so both agree.
    with tempfile.TemporaryDirectory() as tmp:
        pinned = Path(tmp) / "dev.txt"
        pinned.write_text(
            "\n".join(f"{n}=={v}" for n, v in dev.items()) + "\n", encoding="utf-8"
        )
        runtime = resolve(False, [pinned])
    write_lock(
        RUNTIME_LOCK,
        runtime,
        "Runtime dependencies of the server image (backend/Dockerfile).",
    )
    write_lock(DEV_LOCK, dev, "Runtime + dev/test dependencies (CI test job).")
    return check()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="verify the locks, change nothing"
    )
    parser.add_argument(
        "--upgrade", action="store_true", help="ignore the current pins"
    )
    parser.add_argument("--constraints", type=Path, action="append", default=[])
    args = parser.parse_args(argv)
    if args.check:
        return check()
    return lock(args.constraints, args.upgrade)


if __name__ == "__main__":
    sys.exit(main())
