"""Parse generated SDF with libsdformat and compare resolved poses with FK.

Run with the system Python that has the OSRF ``python3-sdformat14`` package
(see the ``sdformat-conformance`` CI job). Without the bindings every test
here is skipped, so local runs still pass.
"""

import json
from math import pi
from pathlib import Path

import pytest

sdformat = pytest.importorskip(
    "sdformat14",
    reason="libsdformat Python bindings (python3-sdformat14) are not installed",
)

from kinforge import api  # noqa: E402
from kinforge.compiler.kinematics import forward_kinematics  # noqa: E402
from kinforge.exporters.sdf import render_sdf  # noqa: E402
from kinforge.model.pose import Pose, Transform  # noqa: E402
from kinforge.utils.names import ns_join  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TOL = 1e-9
MODEL_FRAME = "__model__"

SOURCES = [
    "examples/simple_arm.json",
    "examples/industrial_arm.json",
    "examples/dual_arm.json",
    "examples/warehouse_world.json",
    "tests/fixtures/two_arms.json",
    "tests/fixtures/dual_arm_moved.json",
    "tests/fixtures/inertial/industrial_arm_1_1.json",
    "tests/fixtures/inertial/dual_arm_1_1.json",
    "tests/fixtures/dual_arm_rotated.json",
    "tests/fixtures/pedestal_arm.json",
]


def to_transform(pose3d):
    return Transform.from_pose(
        Pose(
            (pose3d.x(), pose3d.y(), pose3d.z()),
            (pose3d.roll(), pose3d.pitch(), pose3d.yaw()),
        )
    )


def compile_file(path):
    return api.compile(api.load(path))


def load_models(xml):
    root = sdformat.Root()
    root.load_sdf_string(xml.decode())  # raises SDFErrorsException on any error
    if root.world_count():
        world = root.world_by_index(0)
        return [world.model_by_index(i) for i in range(world.model_count())]
    return [root.model()]


def assert_inertial(link, body, key):
    """The inertial's mass, centre-of-mass pose and tensor survive the parse.

    SDF reads ``<inertial><pose>`` in the link frame, and the tensor in the axes
    of that pose, which is how Kinforge defines its authored ``inertial``.
    """
    spec = body.inertial
    inertial = link.inertial()
    assert inertial.mass_matrix().mass() == pytest.approx(spec.mass, abs=TOL), key
    com = spec.com or Pose()
    got = to_transform(inertial.pose())
    assert_same(got, Transform.from_pose(com), key + " centre of mass")
    diagonal = inertial.mass_matrix().diagonal_moments()
    assert (diagonal.x(), diagonal.y(), diagonal.z()) == pytest.approx(
        (spec.ixx, spec.iyy, spec.izz), abs=TOL
    ), key
    products = inertial.mass_matrix().off_diagonal_moments()
    assert (products.x(), products.y(), products.z()) == pytest.approx(
        (spec.ixy, spec.ixz, spec.iyz), abs=TOL
    ), key


def assert_same(got, want, label):
    assert got.translation == pytest.approx(want.translation, abs=TOL), label
    for row_g, row_w in zip(got.rotation, want.rotation, strict=True):
        assert row_g == pytest.approx(row_w, abs=TOL), label


def check(compiled):
    fk = forward_kinematics(compiled, mode="zero")
    checked = 0
    for model in load_models(render_sdf(compiled)):
        inst = compiled.instances[model.name()]
        members = compiled.members_for(inst.name)
        model_world = to_transform(model.semantic_pose().resolve())
        for local, key in {**members.bodies, **members.frames}.items():
            name = ns_join(inst.namespace, local)
            element = (
                model.link_by_name(name)
                if model.link_name_exists(name)
                else model.frame_by_name(name)
            )
            got = model_world.compose(
                to_transform(element.semantic_pose().resolve(MODEL_FRAME))
            )
            assert_same(got, fk.world[key], key)
            checked += 1
            body = compiled.bodies.get(key)
            if body is not None and body.inertial is not None:
                assert_inertial(element, body, key)
                # The centre of mass in the world frame is the link pose carried
                # through the authored offset.
                com = Transform.from_pose(body.inertial.com or Pose())
                resolved = model_world.compose(
                    to_transform(element.semantic_pose().resolve(MODEL_FRAME))
                ).compose(to_transform(element.inertial().pose()))
                assert_same(resolved, fk.world[key].compose(com), key + " world com")
                checked += 1
        for local, key in members.joints.items():
            joint = compiled.joints[key]
            sdf_joint = model.joint_by_name(ns_join(inst.namespace, local))
            pose = sdf_joint.semantic_pose().resolve(MODEL_FRAME)
            pivot = model_world.compose(to_transform(pose))
            want = fk.world[joint.parent].compose(Transform.from_pose(joint.origin))
            assert_same(pivot, want, key)
            checked += 1
            axis = sdf_joint.axis(0)
            if axis is None:
                assert joint.axis is None or joint.type == "fixed", key
                continue
            assert axis.xyz_expressed_in() == ""  # joint frame, as Kinforge defines
            xyz = axis.xyz()
            got_axis = pivot.apply_direction((xyz.x(), xyz.y(), xyz.z()))
            assert got_axis == pytest.approx(want.apply_direction(joint.axis), abs=TOL)
            checked += 1
    return checked


@pytest.mark.parametrize("source", SOURCES)
def test_resolved_poses_match_forward_kinematics(source):
    assert check(compile_file(ROOT / source)) > 0


def test_rotated_parent_with_x_axis_child(tmp_path):
    data = json.loads((ROOT / "examples/dual_arm.json").read_text())
    data["model"]["joints"][0]["origin"] = {"xyz": [0.3, 0, 0.05], "rpy": [0, 0, 0.5]}
    data["model"]["joints"][0]["axis"] = [1, 0, 0]
    data["instances"][1]["pose"] = {"xyz": [2, 1, 0], "rpy": [0, 0, pi / 2]}
    path = tmp_path / "rotated.json"
    path.write_text(json.dumps(data))
    assert check(compile_file(path)) > 0


def test_offset_centre_of_mass_is_checked_on_the_inertial_fixtures():
    """The 1.1 fixtures carry offset and rotated centres of mass and a product of
    inertia, so the inertial pose case is exercised, not skipped."""
    model = compile_file(ROOT / "tests/fixtures/inertial/industrial_arm_1_1.json")
    offsets = [
        key
        for key, body in model.bodies.items()
        if body.inertial is not None and body.inertial.com is not None
    ]
    assert offsets, "the fixture needs a body with an offset centre of mass"
    assert check(model) > len(model.bodies)


@pytest.mark.parametrize("name", ["cube", "cylinder", "sphere", "bracket"])
def test_forge_outputs_load_with_their_mass_and_centre_of_mass(tmp_path, name):
    """``kinforge forge`` writes a one-link SDF that libsdformat reads as meant."""
    from kinforge.cli import main
    from kinforge.importers.urdf import read_urdf

    out = tmp_path / f"{name}.sdf"
    assert main(["forge", "--builtin", name, "--out", str(out), "--mass", "2"]) == 0
    urdf = tmp_path / f"{name}.urdf"
    assert main(["forge", "--builtin", name, "--out", str(urdf), "--mass", "2"]) == 0
    (body,) = read_urdf(urdf).model.bodies.values()
    (model,) = load_models(out.read_bytes())
    assert model.link_count() == 1
    assert_inertial(model.link_by_index(0), body, name)
