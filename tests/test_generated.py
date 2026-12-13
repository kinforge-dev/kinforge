"""Check generated assemblies. Replay a case with pytest -k seed-N."""

import json
from collections import Counter
from logging import ERROR
from math import cos, hypot, sin
from pathlib import Path
from typing import Sequence

import pytest
from defusedxml.ElementTree import fromstring
from generators import DocumentSpec, JointSpec, PoseSpec, document

from kinforge.cli import main
from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.compiler.kinematics import forward_kinematics
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.model.pose import Transform
from kinforge.parser.models_v1 import DocumentV1

SEEDS = tuple(range(200))
MUTATION_SEEDS = (0, 1, 6)
TOLERANCE = 1e-10
Matrix = tuple[tuple[float, ...], ...]
IDENTITY = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def _dot(left: Sequence[float], right: Sequence[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


def _matmul(left: Matrix, right: Matrix) -> Matrix:
    columns = tuple(zip(*right, strict=True))
    return tuple(tuple(_dot(row, column) for column in columns) for row in left)


def _affine(rotation: Matrix, translation: Sequence[float]) -> Matrix:
    return tuple(
        (*row, offset) for row, offset in zip(rotation, translation, strict=True)
    ) + (
        (0.0, 0.0, 0.0, 1.0),
    )


def _pose_matrix(pose: PoseSpec) -> Matrix:
    roll, pitch, yaw = pose["rpy"]
    rx = ((1.0, 0.0, 0.0), (0.0, cos(roll), -sin(roll)), (0.0, sin(roll), cos(roll)))
    ry = (
        (cos(pitch), 0.0, sin(pitch)),
        (0.0, 1.0, 0.0),
        (-sin(pitch), 0.0, cos(pitch)),
    )
    rz = ((cos(yaw), -sin(yaw), 0.0), (sin(yaw), cos(yaw), 0.0), (0.0, 0.0, 1.0))
    return _affine(_matmul(rz, _matmul(ry, rx)), pose["xyz"])


def _motion_matrix(joint: JointSpec, position: float) -> Matrix:
    if joint["type"] == "fixed":
        return _affine(IDENTITY, (0.0, 0.0, 0.0))

    norm = hypot(*joint["axis"])
    unit = tuple(component / norm for component in joint["axis"])
    if joint["type"] == "prismatic":
        return _affine(IDENTITY, tuple(component * position for component in unit))

    # The compiler uses Rodrigues' formula. Compute via a unit quaternion here.
    x, y, z = (component * sin(position / 2) for component in unit)
    w = cos(position / 2)
    rotation = (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )
    return _affine(rotation, (0.0, 0.0, 0.0))


def _assert_pose(actual: Transform, expected: Matrix, label: str) -> None:
    for row, wanted in zip(
        _affine(actual.rotation, actual.translation), expected, strict=True
    ):
        assert row == pytest.approx(wanted, abs=TOLERANCE, rel=0), label


def _assert_forest_and_ownership(model: CompiledModel, source: DocumentSpec) -> None:
    assembly = source["assemblies"][0]
    frame_names = [frame["name"] for frame in source["model"]["frames"]]
    roots = set()
    owned_bodies: Counter[str] = Counter()
    owned_joints: Counter[str] = Counter()
    owned_frames: Counter[str] = Counter()

    assert set(model.instances) == {inst["name"] for inst in source["instances"]}
    for instance in source["instances"]:
        name, prefix = instance["name"], instance["namespace"] + "/"
        members = model.members_for(name)
        assert members.bodies == {local: prefix + local for local in assembly["bodies"]}
        assert members.joints == {local: prefix + local for local in assembly["joints"]}
        assert members.frames == {local: prefix + local for local in frame_names}
        owned_bodies.update(members.bodies.values())
        owned_joints.update(members.joints.values())
        owned_frames.update(members.frames.values())

        root = prefix + assembly["root"]
        assert model.instances[name].root_body == root
        roots.add(root)
        children: dict[str, list[str]] = {key: [] for key in members.bodies.values()}
        for key in members.joints.values():
            joint = model.joints[key]
            assert joint.parent in children and joint.child in children, key
            children[joint.parent].append(joint.child)
        seen: set[str] = set()
        pending = [root]
        while pending:
            body = pending.pop()
            assert body not in seen, f"cycle or multiple parents at {body}"
            seen.add(body)
            pending.extend(children[body])
        assert seen == children.keys(), f"unreachable bodies in {name}"

    assert owned_bodies == Counter(model.bodies.keys())
    assert owned_joints == Counter(model.joints.keys())
    assert owned_frames == Counter(model.frames.keys())
    assert set(model.graph().roots()) == roots


def _assert_kinematics(model: CompiledModel, source: DocumentSpec) -> None:
    world = forward_kinematics(model).world
    assert set(world) == model.bodies.keys() | model.frames.keys()
    for key, pose in world.items():
        x, y, z = pose.rotation
        for i, row in enumerate(pose.rotation):
            dots = tuple(_dot(row, other) for other in pose.rotation)
            assert dots == pytest.approx(IDENTITY[i], abs=TOLERANCE, rel=0), key
        cross = (
            x[1] * y[2] - x[2] * y[1],
            x[2] * y[0] - x[0] * y[2],
            x[0] * y[1] - x[1] * y[0],
        )
        assert cross == pytest.approx(z, abs=TOLERANCE, rel=0), key

    for instance in source["instances"]:
        prefix = instance["namespace"] + "/"
        root = prefix + source["assemblies"][0]["root"]
        _assert_pose(world[root], _pose_matrix(instance["pose"]), root)
        for joint in source["model"]["joints"]:
            parent, child = prefix + joint["parent"], prefix + joint["child"]
            parent_pose = _affine(world[parent].rotation, world[parent].translation)
            origin = _pose_matrix(joint["origin"])
            position = instance["initial_joints"].get(joint["name"], 0.0)
            expected = _matmul(
                _matmul(parent_pose, origin), _motion_matrix(joint, position)
            )
            _assert_pose(world[child], expected, prefix + joint["name"])
        for frame in source["model"]["frames"]:
            key = prefix + frame["name"]
            parent = world[prefix + frame["attached_to"]]
            expected = _matmul(
                _affine(parent.rotation, parent.translation),
                _pose_matrix(frame["pose"]),
            )
            _assert_pose(world[key], expected, key)


def _assert_xml(model: CompiledModel) -> None:
    sdf = render_sdf(model)
    assert render_sdf(model) == sdf
    sdf_root = fromstring(sdf)
    assert sdf_root.tag == "sdf"
    sdf_models = sdf_root.findall(".//model")
    assert Counter(node.attrib["name"] for node in sdf_models) == Counter(
        model.instances.keys()
    )
    for node in sdf_models:
        members = model.members_for(node.attrib["name"])
        links = set(members.bodies.values()) | set(members.frames.values())
        joints = set(members.joints.values()) | {
            f"{key}__fixed" for key in members.frames.values()
        }
        assert Counter(link.attrib["name"] for link in node.findall("link")) == Counter(
            links
        )
        assert Counter(
            joint.attrib["name"] for joint in node.findall("joint")
        ) == Counter(joints)

    # URDF holds one connected tree, so each instance is its own robot.
    for name in model.instances:
        urdf = render_urdf(model, instance=name)
        assert render_urdf(model, instance=name) == urdf
        urdf_root = fromstring(urdf)
        assert urdf_root.tag == "robot"
        members = model.members_for(name)
        links = set(members.bodies.values()) | set(members.frames.values())
        joints = set(members.joints.values()) | {
            f"{key}__fixed" for key in members.frames.values()
        }
        assert Counter(
            link.attrib["name"] for link in urdf_root.findall("link")
        ) == Counter(links)
        assert Counter(
            joint.attrib["name"] for joint in urdf_root.findall("joint")
        ) == Counter(joints)


@pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"seed-{seed}")
def test_generated_invariants(seed: int) -> None:
    """Compile each generated tree and check graph, FK and export invariants."""
    source = document(seed)
    model = compile_v1(DocumentV1.model_validate(source))
    _assert_forest_and_ownership(model, source)
    _assert_kinematics(model, source)
    _assert_xml(model)


def _mutate(source: DocumentSpec, defect: str) -> str:
    joints = source["model"]["joints"]
    assembly = source["assemblies"][0]
    instances = source["instances"]
    if defect == "unknown-endpoint":
        joints[0]["child"] = "missing_body"
        return "/model/joints/0/child"
    if defect == "back-edge":
        # A descendant-to-root edge closes a cycle without adding a second parent.
        joints.append(
            {
                "name": "back_edge",
                "type": "fixed",
                "parent": assembly["bodies"][-1],
                "child": assembly["root"],
                "origin": {"xyz": [0.0, 0.0, 0.0], "rpy": [0.0, 0.0, 0.0]},
            }
        )
        assembly["joints"].append("back_edge")
        return "/assemblies/0/root"
    if defect == "duplicate-instance":
        instances[1]["name"] = instances[0]["name"]
        return "/instances/1/name"
    index, moving = next(
        (i, joint) for i, joint in enumerate(joints) if "axis" in joint
    )
    if defect == "zero-axis":
        moving["axis"] = [0.0, 0.0, 0.0]
        return f"/model/joints/{index}/axis"
    assert defect == "out-of-limits"
    name = moving["name"]
    instances[0]["initial_joints"][name] = moving["limits"]["upper"] + 1.0
    return f"/instances/0/initial_joints/{name}"


@pytest.mark.parametrize("seed", MUTATION_SEEDS, ids=lambda seed: f"seed-{seed}")
@pytest.mark.parametrize(
    "defect,diagnostic",
    [
        ("unknown-endpoint", "KF201"),
        ("back-edge", "KF305"),
        ("duplicate-instance", "KF301"),
        ("zero-axis", "KF103"),
        ("out-of-limits", "KF103"),
    ],
    ids=[
        "unknown-endpoint",
        "back-edge",
        "duplicate-instance",
        "zero-axis",
        "out-of-limits",
    ],
)
def test_generated_mutation(
    seed: int,
    defect: str,
    diagnostic: str,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Reject a single generated defect with its diagnostic and no artifacts."""
    source = document(seed)
    location = _mutate(source, defect)
    input_path = tmp_path / "input.json"
    input_path.write_text(json.dumps(source), encoding="utf-8")
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    with caplog.at_level(ERROR, logger="kinforge.cli"):
        assert (
            main(["build", str(input_path), "--out", str(output_dir / "tree.sdf")]) == 1
        )
    assert f"{diagnostic} {location}:" in caplog.text
    assert list(output_dir.iterdir()) == []
