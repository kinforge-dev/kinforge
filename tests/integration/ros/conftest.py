"""Skip the URDF cross-check unless both consumers are installed.

Locally a missing tool skips with the reason. CI sets KINFORGE_REQUIRE_ROS=1,
which turns a missing tool into a failure so the job cannot pass vacuously.
KINFORGE_ROS_REPORT=path writes the comparison table as markdown.
"""

import os
import shutil
import subprocess  # nosec B404
from collections.abc import Iterator
from pathlib import Path

import pytest
import ros_harness

ROWS: list[ros_harness.Row] = []
NOTES: set[str] = set()  # distinct check_urdf error lines, for the report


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
