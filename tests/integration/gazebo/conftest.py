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
    measured: str,
) -> None:
    """Remember what a test measured. The test's own assertions decide pass or fail.

    The case reads ``passed`` unless a test that uses it fails later; the hook
    below then turns it into ``failed`` with the reason.
    """
    previous = CONFORMANCE.get(case, {})
    CONFORMANCE[case] = {
        "status": previous.get("status", "passed"),
        "translation_error_m": translation,
        "angle_error_rad": angle,
        "tolerance_translation_m": tol_translation,
        "tolerance_angle_rad": tol_angle,
        "measured": measured,
        "detail": previous.get("detail", ""),
    }


# Tests that run the dual-arm world; a failure in one of them is a failure of the case,
# even when it happened before anything was measured (a timeout, a missing plugin).
DUAL_ARM_FIXTURES = {"session", "joint_session"}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if not report.failed or not DUAL_ARM_FIXTURES & set(item.fixturenames):
        return
    lines = [line for line in report.longreprtext.splitlines() if line.strip()]
    reason = (
        f"{item.name} failed in {report.when}: {lines[-1] if lines else 'no detail'}"
    )
    entry = CONFORMANCE.setdefault("dual_arm", {})
    entry["status"] = "failed"
    entry["detail"] = "; ".join(filter(None, [str(entry.get("detail", "")), reason]))[
        :600
    ]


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
