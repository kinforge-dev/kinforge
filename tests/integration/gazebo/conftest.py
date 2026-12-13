"""Gazebo smoke tests need the Gazebo server and the transport Python bindings.

Locally they skip with a stated reason. In CI, ``KINFORGE_REQUIRE_GAZEBO=1``
turns a missing installation into a failure, so a broken setup cannot pass
silently.
"""

import importlib.util
import os
import shutil

import pytest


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
