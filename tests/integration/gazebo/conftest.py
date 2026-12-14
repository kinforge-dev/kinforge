"""Gazebo smoke tests need the Gazebo server and the transport Python bindings.

Locally they skip with a stated reason. In CI, ``KINFORGE_REQUIRE_GAZEBO=1``
turns a missing installation into a failure, so a broken setup cannot pass
silently.
"""

import importlib.util
import json
import os
import shutil
import subprocess  # nosec B404
from pathlib import Path

import pytest

CONFORMANCE: dict[str, dict[str, object]] = {}


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "gazebo: needs a headless Gazebo Harmonic server (advisory CI job)"
    )


def _missing() -> str | None:
    if shutil.which("gz") is None:
        return "the 'gz' command is not installed"
    for module in ("gz.transport13", "gz.msgs10"):
        try:
            found = importlib.util.find_spec(module)
        except ModuleNotFoundError:
            found = None
        if found is None:
            return f"the Python module {module} is not installed"
    return None


@pytest.fixture(scope="session")
def gazebo():
    reason = _missing()
    if reason is not None:
        if os.environ.get("KINFORGE_REQUIRE_GAZEBO") == "1":
            pytest.fail(f"Gazebo is required but {reason}")
        pytest.skip(f"Gazebo Harmonic is not available: {reason}")


def record_conformance(
    case: str,
    translation: float,
    angle: float,
    tol_translation: float,
    tol_angle: float,
) -> None:
    """Remember a case's largest pose errors; the status follows from the tolerances."""
    ok = translation <= tol_translation and angle <= tol_angle
    CONFORMANCE[case] = {
        "status": "passed" if ok else "failed",
        "translation_error_m": translation,
        "angle_error_rad": angle,
        "tolerance_translation_m": tol_translation,
        "tolerance_angle_rad": tol_angle,
        "detail": "" if ok else "a link pose is outside the tolerance",
    }


def _versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for package in ("gz-sim8-cli", "libsdformat14"):
        try:
            out = subprocess.run(  # nosec B603 B607
                ["dpkg-query", "-W", "-f=${Version}", package],
                capture_output=True,
                text=True,
            ).stdout
        except OSError:  # not a Debian system
            out = ""
        if out:
            versions[package] = out
    return versions


@pytest.fixture(scope="session", autouse=True)
def conformance_report():
    yield
    target = os.environ.get("KINFORGE_CONFORMANCE_REPORT")
    if not target or not CONFORMANCE:
        return
    report = {
        "version": 1,
        "target": "sdf",
        "tools": _versions(),
        "cases": CONFORMANCE,
    }
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
