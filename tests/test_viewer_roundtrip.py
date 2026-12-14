"""The UR5e, read and re-exported by Kinforge, against viser's own URDF loader.

Skips without network, viser, yourdfpy or xacro. Nothing downloaded is kept.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATIONS = [
    [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    [0.3, -1.2, 1.1, -0.7, 0.5, 0.9],
    [-1.5, -0.4, 2.0, -2.4, 1.2, -0.2],
]


def _tool(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def ur5e(tmp_path_factory: pytest.TempPathFactory):
    pytest.importorskip("viser")
    pytest.importorskip("yourdfpy")
    pytest.importorskip("xacro")
    pytest.importorskip("numpy")
    tool = _tool("ur5e")
    try:
        urdf, packages = tool.prepare(tmp_path_factory.mktemp("ur5e"))
    except tool.Ur5eUnavailable as exc:
        pytest.skip(str(exc))
    return urdf, packages


def test_reexported_ur5e_has_the_same_link_poses(ur5e, tmp_path: Path) -> None:
    import numpy

    from kinforge.compiler.kinematics import forward_kinematics
    from kinforge.importers.urdf import read_urdf

    roundtrip = _tool("roundtrip")
    urdf, packages = ur5e
    again = roundtrip.reexport(urdf, tmp_path / "ur5e_kinforge.urdf")
    original = roundtrip.load(urdf, packages)
    exported = roundtrip.load(again, packages)
    model = read_urdf(urdf).model
    assert sorted(original.link_map) == sorted(exported.link_map)
    # the export sorts joints by name, so only the set of names is compared
    assert sorted(original.actuated_joint_names) == sorted(
        exported.actuated_joint_names
    )
    names = original.actuated_joint_names
    for values in CONFIGURATIONS:
        joints = dict(zip(names, values, strict=True))
        a = roundtrip.link_poses(original, joints)
        b = roundtrip.link_poses(exported, joints)
        kin = forward_kinematics(model, mode="zero", overrides=joints)
        for link, expected in a.items():
            numpy.testing.assert_allclose(b[link], expected, atol=1e-9)
            t = kin.world[link]
            matrix = numpy.array(
                [[*t.rotation[i], t.translation[i]] for i in range(3)] + [[0, 0, 0, 1]]
            )
            numpy.testing.assert_allclose(matrix, expected, atol=1e-9)


def test_every_visual_mesh_keeps_its_pose_and_file(ur5e, tmp_path: Path) -> None:
    import numpy

    from kinforge.importers.urdf import read_urdf
    from kinforge.viewer.scene import build_scene

    roundtrip = _tool("roundtrip")
    urdf, packages = ur5e
    again = roundtrip.reexport(urdf, tmp_path / "ur5e_kinforge.urdf")
    original = roundtrip.load(urdf, packages)
    exported = roundtrip.load(again, packages)
    model = read_urdf(urdf).model
    meshes = roundtrip.visual_meshes(original)
    assert len(meshes) == 7  # the UR5e draws seven link meshes
    assert roundtrip.visual_meshes(exported) == meshes  # same files, same scale
    for values in CONFIGURATIONS:
        joints = dict(zip(original.actuated_joint_names, values, strict=True))
        want = roundtrip.visual_poses(original, joints)
        got = roundtrip.visual_poses(exported, joints)
        scene = {
            n.key: n for n in build_scene(model, mode="zero", overrides=joints).bodies
        }
        for (link, index), expected in want.items():
            numpy.testing.assert_allclose(got[(link, index)], expected, atol=1e-9)
            node = scene[link]
            shape = node.shapes[0]
            body = numpy.array(
                [[*node.rotation[i], node.translation[i]] for i in range(3)]
                + [[0, 0, 0, 1]]
            )
            local = numpy.eye(4)
            local[:3, 3] = shape.offset
            if shape.rotation is not None:
                local[:3, :3] = shape.rotation
            numpy.testing.assert_allclose(body @ local, expected, atol=1e-9)
