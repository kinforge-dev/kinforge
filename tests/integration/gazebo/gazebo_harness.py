"""Run a headless Gazebo server in its own process group and read it back.

Every wait is bounded, and teardown signals only the process group that this
module started. ``ProcessGroup`` knows nothing about Gazebo, so the harness
itself can be tested without a simulator.
"""

from __future__ import annotations

import os
import signal
import subprocess  # nosec B404
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

READY_TIMEOUT = 30.0
STEP_TIMEOUT = 20.0
TERM_GRACE = 5.0


def joint_positions(message) -> dict[str, float]:
    """Joint name to first-axis position from a ``gz.msgs.Model`` joint-state message."""
    return {joint.name: joint.axis1.position for joint in message.joint}


def model_names(message) -> set[str]:
    """Names in a ``gz.msgs.Pose_V`` message."""
    return {pose.name for pose in message.pose}


class HarnessTimeout(AssertionError):
    """A bounded wait ran out; the message carries the server log tail."""


ENGINE_NAME = "libgz-physics-dartsim-plugin.so"


def physics_engine_path(workdir: Path) -> str:
    """A folder for ``GZ_SIM_PHYSICS_ENGINE_PATH`` that holds the dartsim engine.

    The Debian package ``libgz-physics7-dartsim`` installs the engine as
    ``libgz-physics7-dartsim-plugin.so.7`` (the unversioned name ``gz sim`` asks
    for comes only with the ``-dev`` package), so without help the server logs
    "Failed to find plugin [gz-physics-dartsim-plugin]" and runs no physics. This
    links the installed file under the name Gazebo looks for, inside ``workdir``.
    ``KINFORGE_GZ_PHYSICS_ENGINE_PATH`` overrides the search. An empty string means
    no engine file was found and Gazebo's own search is used.
    """
    given = os.environ.get("KINFORGE_GZ_PHYSICS_ENGINE_PATH")
    if given:
        return given
    candidates = sorted(
        Path("/usr/lib").glob("*/gz-physics-*/engine-plugins/*dartsim-plugin.so*")
    )
    if not candidates:
        return ""
    folder = workdir / "engines"
    folder.mkdir(parents=True, exist_ok=True)
    link = folder / ENGINE_NAME
    if not link.exists():
        link.symlink_to(candidates[0])
    return str(folder)


def log_tail(path: Path, lines: int = 25) -> str:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return "(no server log)"
    return "\n".join(text.splitlines()[-lines:])


class ProcessGroup:
    """A child in a new session, so one signal reaches all of its processes."""

    def __init__(
        self, command: Sequence[str], env: Mapping[str, str], log: Path
    ) -> None:
        self.log = log
        self._out = log.open("wb")
        self.process = subprocess.Popen(  # nosec B603
            list(command),
            env=dict(env),
            stdout=self._out,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        self.pgid = os.getpgid(self.process.pid)

    def exited(self) -> bool:
        return self.process.poll() is not None

    def wait_for(self, ready: Callable[[], bool], timeout: float, what: str) -> float:
        """Poll ``ready`` until true; fail fast if the child exits first."""
        start = time.monotonic()
        while True:
            if ready():
                return time.monotonic() - start
            if self.exited():
                raise HarnessTimeout(
                    f"server exited with {self.process.returncode} before {what}\n"
                    + log_tail(self.log)
                )
            if time.monotonic() - start > timeout:
                raise HarnessTimeout(
                    f"timed out after {timeout:.1f}s waiting for {what}\n"
                    + log_tail(self.log)
                )
            time.sleep(0.05)

    def group_alive(self) -> bool:
        try:
            os.killpg(self.pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:  # pragma: no cover - the group is ours
            return True
        return True

    def stop(self, grace: float = TERM_GRACE) -> None:
        """SIGTERM the group, then SIGKILL it after ``grace`` seconds."""
        try:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(self.pgid, sig)
                except ProcessLookupError:
                    break
                deadline = time.monotonic() + (grace if sig == signal.SIGTERM else 5)
                while time.monotonic() < deadline:
                    self.process.poll()  # reap the leader so it is not a zombie
                    if not self.group_alive():
                        break
                    time.sleep(0.05)
                else:
                    continue
                break
        finally:
            self.process.poll()
            self._out.close()


class GazeboSession:
    """One paused ``gz sim -s`` server plus a transport node that reads it."""

    def __init__(
        self,
        world: Path,
        workdir: Path,
        world_name: str = "generated",
        joint_models: Sequence[str] = (),
    ):
        from gz.msgs10.model_pb2 import Model
        from gz.msgs10.pose_v_pb2 import Pose_V
        from gz.msgs10.world_stats_pb2 import WorldStatistics  # noqa: F401
        from gz.transport13 import Node

        self.world_name = world_name
        self.workdir = workdir
        self.stats = None
        self.poses = None
        self.pose_count = 0
        self.joint_models = tuple(joint_models)
        self.joints: dict[str, object] = {}
        self.joint_counts = dict.fromkeys(self.joint_models, 0)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(workdir / "home"),
            "GZ_PARTITION": f"kinforge-{uuid.uuid4().hex[:12]}",
            "GZ_SIM_RESOURCE_PATH": str(world.parent),
            "LANG": "C.UTF-8",
        }
        engines = physics_engine_path(workdir)
        if engines:
            env["GZ_SIM_PHYSICS_ENGINE_PATH"] = engines
        (workdir / "home").mkdir(parents=True, exist_ok=True)
        # The transport node reads its partition from this process's environment.
        self._previous_partition = os.environ.get("GZ_PARTITION")
        os.environ["GZ_PARTITION"] = env["GZ_PARTITION"]
        self.node = Node()
        self.node.subscribe(Pose_V, f"/world/{world_name}/pose/info", self._on_pose)
        self.node.subscribe(
            WorldStatistics, f"/world/{world_name}/stats", self._on_stats
        )
        for name in self.joint_models:  # needs the JointStatePublisher plugin
            self.node.subscribe(
                Model,
                f"/world/{world_name}/model/{name}/joint_state",
                lambda msg, name=name: self._on_joints(name, msg),
            )
        self.group = ProcessGroup(
            ["gz", "sim", "-s", "-v", "3", str(world)], env, workdir / "server.log"
        )

    def _on_pose(self, msg) -> None:
        self.poses = msg
        self.pose_count += 1

    def _on_joints(self, name: str, msg) -> None:
        self.joints[name] = msg
        self.joint_counts[name] += 1

    def _on_stats(self, msg) -> None:
        self.stats = msg

    def diagnostics(self) -> str:
        try:
            topics = sorted(self.node.topic_list())
            services = sorted(self.node.service_list())
        except Exception as exc:  # noqa: BLE001 - diagnostics only
            topics, services = [f"(listing failed: {exc})"], []
        return (
            f"topics: {topics}\nservices: {services}\n"
            f"pose messages: {self.pose_count}\n" + log_tail(self.group.log)
        )

    def wait_ready(self, timeout: float = READY_TIMEOUT) -> float:
        """Seconds until the world's control service is discoverable."""
        service = f"/world/{self.world_name}/control"
        seconds = self._wait(
            lambda: service in self.node.service_list(), timeout, service
        )
        log = self.group.log.read_text(errors="replace")
        for marker in ("Failed to load system plugin", "Failed to find plugin"):
            if marker in log:
                raise HarnessTimeout(
                    f"Gazebo reported {marker!r}: a system or physics-engine plugin "
                    "could not be loaded, so the simulation would not run physics. "
                    "Install libgz-sim8-plugins and libgz-physics7-dartsim, or set "
                    "KINFORGE_GZ_PHYSICS_ENGINE_PATH\n" + log_tail(self.group.log)
                )
        return seconds

    def wait_models(
        self, names: Sequence[str], timeout: float = READY_TIMEOUT
    ) -> float:
        """Seconds until a pose message names every model in ``names``."""
        wanted = set(names)
        return self._wait(
            lambda: self.poses is not None and wanted <= model_names(self.poses),
            timeout,
            f"models {sorted(wanted)} in the pose stream",
        )

    def _wait(self, ready: Callable[[], bool], timeout: float, what: str) -> float:
        try:
            return self.group.wait_for(ready, timeout, what)
        except HarnessTimeout as exc:
            raise HarnessTimeout(f"{exc}\n{self.diagnostics()}") from None

    def step(self, count: int, timeout: float = STEP_TIMEOUT):
        """Advance ``count`` iterations and return the next pose message."""
        from gz.msgs10.boolean_pb2 import Boolean
        from gz.msgs10.world_control_pb2 import WorldControl

        done = (self.stats.iterations if self.stats else 0) + count
        seen = self.pose_count
        seen_joints = dict(self.joint_counts)
        request = WorldControl()
        request.multi_step = count
        ok, reply = self.node.request(
            f"/world/{self.world_name}/control",
            request,
            WorldControl,
            Boolean,
            int(timeout * 1000),
        )
        if not (ok and reply.data):
            raise HarnessTimeout(f"step request failed\n{self.diagnostics()}")
        self._wait(
            lambda: (self.stats is not None and self.stats.iterations >= done)
            and self.pose_count > seen
            and all(self.joint_counts[m] > seen_joints[m] for m in self.joint_models),
            timeout,
            f"iteration {done}, a pose message and a joint state for each of "
            f"{list(self.joint_models)}",
        )
        return self.stats, self.poses

    def close(self) -> None:
        self.group.stop()
        if self._previous_partition is None:
            os.environ.pop("GZ_PARTITION", None)
        else:
            os.environ["GZ_PARTITION"] = self._previous_partition
