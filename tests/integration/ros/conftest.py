"""Skip the URDF cross-check unless both consumers are installed.

Locally a missing tool skips with the reason. CI sets KINFORGE_REQUIRE_ROS=1,
which turns a missing tool into a failure so the job cannot pass vacuously.
KINFORGE_ROS_REPORT=path writes the comparison table as markdown.
KINFORGE_CONFORMANCE_REPORT=path writes the results as the URDF target report
of ``scripts/conformance_report.py``.
"""

import json
import os
import shutil
import subprocess  # nosec B404
from collections.abc import Iterator
from pathlib import Path

import pytest
import ros_harness

ROWS: list[ros_harness.Row] = []
NOTES: set[str] = set()  # distinct check_urdf error lines, for the report
CHECKED: dict[str, bool] = {}  # fixture -> check_urdf accepted the robot
# fixture name here -> case id in tests/conformance/manifest.json
CONFORMANCE_CASES = {
    "industrial_arm": "industrial_arm",
    "mixed_chain": "mixed_chain",
    "dual_arm_left": "dual_arm",
    "dual_arm_right": "dual_arm",
}


def _tool_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    try:
        import pinocchio

        versions["pinocchio"] = pinocchio.__version__
    except ImportError:  # pragma: no cover
        pass
    if shutil.which("check_urdf"):
        try:
            dpkg = subprocess.run(  # nosec B603 B607
                ["dpkg-query", "-W", "-f=${Version}", "liburdfdom-tools"],
                capture_output=True,
                text=True,
            ).stdout
        except OSError:  # not a Debian system
            dpkg = ""
        versions["liburdfdom-tools"] = dpkg or "version unknown"
    return versions


FAILED_CASES: dict[str, str] = {}  # manifest case -> why a test of it failed


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):  # type: ignore[no-untyped-def]
    """A failure while setting up or running a test of a case fails the case,
    even when it happened before anything was measured."""
    outcome = yield
    report = outcome.get_result()
    params = getattr(getattr(item, "callspec", None), "params", {})
    case = CONFORMANCE_CASES.get(str(params.get("name")))
    if report.failed and case is not None:
        lines = [line for line in report.longreprtext.splitlines() if line.strip()]
        reason = f"{item.name} failed in {report.when}: {lines[-1] if lines else 'no detail'}"
        FAILED_CASES[case] = "; ".join(
            filter(None, [FAILED_CASES.get(case, ""), reason])
        )[:600]


def write_conformance_report(path: Path) -> None:
    """One entry per manifest case that produced rows; a case with none is absent."""
    cases: dict[str, dict[str, object]] = {}
    for fixture, case in CONFORMANCE_CASES.items():
        rows = [r for r in ROWS if r.fixture == fixture]
        if not rows and fixture not in CHECKED:
            continue
        bad = [r for r in rows if not r.ok]
        unparsed = [
            f
            for f, ok in CHECKED.items()
            if CONFORMANCE_CASES.get(f) == case and not ok
        ]
        previous = cases.get(case, {})
        translation = max(
            [r.translation_error for r in rows]
            + [float(previous.get("translation_error_m") or 0.0)]
        )
        angle = max(
            [r.angle_error for r in rows]
            + [float(previous.get("angle_error_rad") or 0.0)]
        )
        details = [str(previous.get("detail", ""))] if previous.get("detail") else []
        if bad:
            details.append(
                f"{fixture}: {len(bad)} of {len(rows)} comparisons out of tolerance"
            )
        if unparsed:
            details.append(f"check_urdf rejected {', '.join(unparsed)}")
        failed = previous.get("status") == "failed" or bool(bad or unparsed)
        cases[case] = {
            "status": "failed" if failed else "passed",
            "translation_error_m": translation,
            "angle_error_rad": angle,
            "tolerance_translation_m": ros_harness.TOL_LENGTH,
            "tolerance_angle_rad": ros_harness.TOL_ANGLE,
            "detail": "; ".join(dict.fromkeys(details)),
        }
    for case, reason in FAILED_CASES.items():
        entry = cases.setdefault(
            case, {"translation_error_m": None, "angle_error_rad": None}
        )
        entry["status"] = "failed"
        entry["detail"] = "; ".join(
            filter(None, [str(entry.get("detail", "")), reason])
        )
    for entry in cases.values():
        entry["measured"] = (
            "Pinocchio link poses of the exported URDF against forward_kinematics, "
            "in the zero, default and joint-limit states"
        )
    report = {"version": 1, "target": "urdf", "tools": _tool_versions(), "cases": cases}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _unavailable(reason: str) -> None:
    if os.environ.get("KINFORGE_REQUIRE_ROS") == "1":
        pytest.fail(f"KINFORGE_REQUIRE_ROS=1 but {reason}", pytrace=False)
    pytest.skip(reason)


@pytest.fixture(scope="session")
def pin():  # type: ignore[no-untyped-def]
    try:
        import pinocchio
    except ImportError:
        _unavailable(
            "Pinocchio is not installed (pip install pin==4.1.0 -c tests/integration/ros/constraints.txt)"
        )
    return pinocchio


@pytest.fixture(scope="session")
def check_urdf() -> str:
    found = shutil.which("check_urdf")
    if found is None:
        _unavailable("check_urdf is not on PATH (apt-get install liburdfdom-tools)")
    return str(found)


@pytest.fixture(scope="session", autouse=True)
def report() -> Iterator[None]:
    yield
    conformance = os.environ.get("KINFORGE_CONFORMANCE_REPORT")
    if conformance:
        write_conformance_report(Path(conformance))
    target = os.environ.get("KINFORGE_ROS_REPORT")
    if not target or not (ROWS or NOTES):
        return
    versions = ["## URDF cross-check", ""]
    try:
        import pinocchio

        versions.append(f"- Pinocchio {pinocchio.__version__}")
    except ImportError:  # pragma: no cover
        pass
    tool = shutil.which("check_urdf")
    if tool:
        try:
            dpkg = subprocess.run(  # nosec B603 B607
                ["dpkg-query", "-W", "-f=${Package} ${Version}", "liburdfdom-tools"],
                capture_output=True,
                text=True,
            ).stdout
        except OSError:  # not a Debian system
            dpkg = ""
        versions.append(f"- check_urdf at {tool} ({dpkg or 'version unknown'})")
    notes = (
        ["", "check_urdf messages:", "", *(f"- `{n}`" for n in sorted(NOTES))]
        if NOTES
        else []
    )
    Path(target).write_text(
        "\n".join([*versions, "", ros_harness.table(ROWS), *notes, ""])
    )
