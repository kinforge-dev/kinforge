"""The harness itself, with a fake server: no simulator needed."""

import sys
import time
from types import SimpleNamespace

import pytest
from gazebo_harness import HarnessTimeout, ProcessGroup, joint_positions, model_names


def sleeper(tmp_path):
    code = (
        "import subprocess, sys, time; "
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        "time.sleep(60)"
    )
    return ProcessGroup([sys.executable, "-c", code], {}, tmp_path / "fake.log")


def test_short_readiness_timeout_raises_and_teardown_kills_the_group(tmp_path):
    group = sleeper(tmp_path)
    start = time.monotonic()
    with pytest.raises(
        HarnessTimeout, match="timed out after 0.5s waiting for the fake"
    ):
        group.wait_for(lambda: False, 0.5, "the fake world")
    assert time.monotonic() - start < 5
    assert group.group_alive()  # the child and its grandchild are still running
    group.stop(grace=2)
    assert not group.group_alive()
    assert group.process.poll() is not None


def test_a_server_that_exits_early_fails_fast_with_its_log(tmp_path):
    code = "import sys; print('boom: no such resource'); sys.exit(3)"
    group = ProcessGroup([sys.executable, "-c", code], {}, tmp_path / "early.log")
    start = time.monotonic()
    with pytest.raises(
        HarnessTimeout, match="(?s)exited with 3.*boom: no such resource"
    ):
        group.wait_for(lambda: False, 30, "the world")
    assert time.monotonic() - start < 10
    group.stop(grace=1)
    assert not group.group_alive()


def test_ready_returns_the_elapsed_time(tmp_path):
    group = sleeper(tmp_path)
    try:
        assert group.wait_for(lambda: True, 5, "now") < 1
    finally:
        group.stop(grace=2)
    assert not group.group_alive()


def test_joint_positions_and_model_names_read_the_message_fields():
    model = SimpleNamespace(
        joint=[
            SimpleNamespace(name="shoulder", axis1=SimpleNamespace(position=0.25)),
            SimpleNamespace(name="elbow", axis1=SimpleNamespace(position=-1.0)),
        ]
    )
    assert joint_positions(model) == {"shoulder": 0.25, "elbow": -1.0}
    poses = SimpleNamespace(
        pose=[SimpleNamespace(name="left"), SimpleNamespace(name="a")]
    )
    assert model_names(poses) == {"left", "a"}
