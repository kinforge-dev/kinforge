"""Read a URDF with Kinforge, export it again, and check it with viser's loader.

yourdfpy is the URDF library behind viser's ``ViserUrdf``. It computes link
poses from the URDF text on its own, so it is an independent check on
Kinforge's own forward kinematics.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kinforge.exporters.urdf import render_urdf
from kinforge.importers.urdf import read_urdf


def reexport(urdf: Path, out: Path) -> Path:
    """Write ``urdf`` as Kinforge exports it and return ``out``."""
    model = read_urdf(urdf).model
    (name,) = model.instances
    out.write_bytes(render_urdf(model, robot_name=name))
    return out


def load(urdf: Path, packages: dict[str, Path], *, meshes: bool = False) -> Any:
    """Load ``urdf`` with yourdfpy, resolving ``package://`` through ``packages``."""
    import yourdfpy

    def handler(fname: str) -> str:
        if fname.startswith("package://"):
            name, _, rest = fname[len("package://") :].partition("/")
            return str(packages[name] / rest)
        return fname

    return yourdfpy.URDF.load(
        str(urdf),
        filename_handler=handler,
        load_meshes=meshes,
        load_collision_meshes=False,
        build_scene_graph=True,
    )


def link_poses(robot: Any, joints: dict[str, float]) -> dict[str, Any]:
    """World-from-link transforms (4x4) of every link at ``joints``."""
    robot.update_cfg(joints)
    return {name: robot.get_transform(name) for name in robot.link_map}


def visual_poses(robot: Any, joints: dict[str, float]) -> dict[tuple[str, int], Any]:
    """World pose (4x4) of every visual geometry, keyed by link and index."""
    import numpy

    robot.update_cfg(joints)
    poses = {}
    for name, link in robot.link_map.items():
        base = robot.get_transform(name)
        for index, visual in enumerate(link.visuals):
            origin = visual.origin if visual.origin is not None else numpy.eye(4)
            poses[(name, index)] = base @ origin
    return poses


def visual_meshes(robot: Any) -> dict[tuple[str, int], tuple[str, Any]]:
    """The mesh file name and scale of every visual mesh, keyed like ``visual_poses``."""
    found = {}
    for name, link in robot.link_map.items():
        for index, visual in enumerate(link.visuals):
            mesh = visual.geometry.mesh
            if mesh is not None:
                scale = (
                    None if mesh.scale is None else tuple(float(v) for v in mesh.scale)
                )
                found[(name, index)] = (mesh.filename, scale)
    return found
