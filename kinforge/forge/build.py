"""Build, check and write the files of one forged robot."""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from typing import Literal

from defusedxml.ElementTree import fromstring  # type: ignore[import-untyped]

from kinforge.assets import resolve_assets
from kinforge.compiler.compiled import CompiledInstance, CompiledModel
from kinforge.errors import Diagnostic, ExportError
from kinforge.exporters.artifacts import write_artifacts
from kinforge.exporters.sdf import render_sdf
from kinforge.exporters.urdf import render_urdf
from kinforge.forge.mass import Solid, analyse, box_solid, inertia
from kinforge.forge.stl import Triangle
from kinforge.importers.urdf import read_urdf
from kinforge.model.body import Body, Geometry
from kinforge.model.inertia import Inertial
from kinforge.model.pose import Pose

Format = Literal["urdf", "sdf"]
UNITS = {"m": 1.0, "mm": 0.001}
DEFAULT_DENSITY = 1000.0  # kg/m^3, used when neither --mass nor --density is given
MESH_DIR = "meshes"


@dataclass(frozen=True)
class Forged:
    """The files to write and what was decided on the way."""

    files: dict[Path, bytes]
    diagnostics: tuple[Diagnostic, ...]
    model: CompiledModel
    out: Path
    mass: float
    mesh_uri: str


def safe_name(text: str) -> str:
    """A name safe for URDF, SDF and a file name."""
    name = re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")
    return name or "mesh"


def _warning(code: str, message: str, remedy: str = "") -> Diagnostic:
    return Diagnostic("", code, message, remedy=remedy, severity="warning")


def _clean(value: float, scale: float) -> float:
    """Twelve significant digits, and zero for rounding noise next to ``scale``."""
    if abs(value) <= 1e-12 * scale:
        return 0.0
    return float(f"{value:.12g}")


def _inertial(solid: Solid, mass: float) -> Inertial:
    ixx, iyy, izz, ixy, ixz, iyz = inertia(solid, mass)
    scale = max(ixx, iyy, izz)
    x, y, z = solid.center
    reach = max(abs(x), abs(y), abs(z), max(solid.box.size))
    value = Inertial(
        _clean(mass, 0.0),
        _clean(ixx, 0.0),
        _clean(iyy, 0.0),
        _clean(izz, 0.0),
        _clean(ixy, scale),
        _clean(ixz, scale),
        _clean(iyz, scale),
        com=Pose(xyz=(_clean(x, reach), _clean(y, reach), _clean(z, reach)), rpy=None),
    )
    value.validate()
    return value


def build_model(
    triangles: list[Triangle],
    *,
    name: str,
    mesh_name: str,
    factor: float,
    file_unit: float = 1.0,
    mass: float | None,
    density: float | None,
    collision: Literal["mesh", "box"],
) -> tuple[CompiledModel, float, list[Diagnostic]]:
    """A one-link model for a mesh, its mass, and the warnings found."""
    metres = factor * file_unit
    scaled = [
        tuple((x * metres, y * metres, z * metres) for x, y, z in tri)  # type: ignore[misc]
        for tri in triangles
    ]
    notes: list[Diagnostic] = []
    try:
        solid = analyse(scaled)
    except ValueError as exc:
        raise ExportError(diagnostics=(Diagnostic("", "KF101", str(exc)),)) from exc
    try:
        _inertial(solid, 1.0)
    except ValueError:  # an integrated tensor that is not physical
        solid = box_solid(solid.box, "the integrated inertia is not physical")
    if not solid.closed:
        notes.append(
            _warning(
                "KF113",
                f"The mesh is not a closed solid ({solid.reason}); its bounding box "
                "stands in for it as a uniform box when computing mass properties",
                "Repair the mesh so every edge joins two triangles.",
            )
        )
    elif solid.flipped:
        notes.append(
            _warning(
                "KF114",
                "The triangles are wound inward; the sign of the volume was corrected",
                "Flip the normals in the source mesh.",
            )
        )
    if mass is None:
        if density is None:
            density = DEFAULT_DENSITY
            notes.append(
                _warning(
                    "KF115",
                    f"The mass is approximate: a density of {DEFAULT_DENSITY:g} kg/m^3 "
                    "was assumed",
                    "Pass --mass or --density.",
                )
            )
        mass = density * solid.volume
    inertial = _inertial(solid, mass)
    mass = inertial.mass
    uri = f"{MESH_DIR}/{mesh_name}"
    scale = (factor, factor, factor) if factor != 1.0 else None
    visual = Geometry("mesh", uri=uri, scale=scale)
    if collision == "box":
        box = solid.box
        hull = Geometry("box", size=box.size, origin=Pose(xyz=box.center, rpy=None))
    else:
        hull = replace(visual)
    body = Body(name, mass=mass, visual=visual, collision=hull, inertial=inertial)
    model = CompiledModel(
        {name: body}, {}, {}, {name: CompiledInstance(name, None, name)}
    )
    return model, mass, notes


def _insert_comment(data: bytes, text: str) -> bytes:
    """Put an XML comment on the line after the declaration."""
    head, _, rest = data.partition(b"\n")
    return head + b"\n<!-- " + text.replace("--", "- -").encode() + b" -->\n" + rest


def render(
    model: CompiledModel, fmt: Format, name: str, notes: list[Diagnostic]
) -> bytes:
    data = render_urdf(model, robot_name=name) if fmt == "urdf" else render_sdf(model)
    if any(d.code == "KF115" for d in notes):
        data = _insert_comment(
            data,
            "kinforge forge: the mass is approximate; a density of "
            f"{DEFAULT_DENSITY:g} kg/m^3 was assumed. Give the mass or the density.",
        )
    return data


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))


def check_output(forged: Forged, fmt: Format, root: Path) -> None:
    """Read the written output back and compare it with what was meant.

    URDF is read with Kinforge's own reader and its inertial compared. SDF has no
    reader, so its XML is parsed for the link and mass and the same model is
    checked. In both, the mesh must resolve inside the output directory to the
    bytes that were copied.
    """
    out = root / forged.out.name
    (body,) = forged.model.bodies.values()
    meant = body.inertial
    assert meant is not None and meant.com is not None and meant.com.xyz is not None
    if fmt == "urdf":
        (read,) = read_urdf(out).model.bodies.values()
        got = read.inertial
        same = (
            got is not None
            and got.com is not None
            and got.com.xyz is not None
            and all(
                _close(a, b)
                for a, b in zip(
                    (
                        got.mass,
                        got.ixx,
                        got.iyy,
                        got.izz,
                        got.ixy,
                        got.ixz,
                        got.iyz,
                        *got.com.xyz,
                    ),
                    (
                        meant.mass,
                        meant.ixx,
                        meant.iyy,
                        meant.izz,
                        meant.ixy,
                        meant.ixz,
                        meant.iyz,
                        *meant.com.xyz,
                    ),
                    strict=True,
                )
            )
        )
        if not same:
            raise ExportError("The output inertial differs from what was computed")
    else:
        links = fromstring(out.read_bytes()).findall(".//link")
        if len(links) != 1:
            raise ExportError(f"The SDF has {len(links)} links; expected one")
        node = links[0].find("inertial/mass")
        if (
            node is None
            or node.text is None
            or not _close(float(node.text), meant.mass)
        ):
            raise ExportError("The SDF mass differs from what was computed")
        forged.model.validate()
    records, issues = resolve_assets(forged.model, out)
    if issues:
        raise ExportError(diagnostics=tuple(issues))
    copied = {
        sha256(data).hexdigest()
        for path, data in forged.files.items()
        if path.parent.name == MESH_DIR
    }
    if {r.sha256 for r in records if r.kind == "relative"} != copied:
        raise ExportError("The mesh in the output does not match the copied file")


def plan(
    triangles: list[Triangle],
    mesh_bytes: bytes,
    *,
    out: Path,
    name: str,
    mesh_name: str,
    fmt: Format,
    units: str,
    scale: float,
    file_unit: float = 1.0,
    mass: float | None,
    density: float | None,
    collision: Literal["mesh", "box"],
    strict: bool,
) -> Forged:
    """Everything to write for one mesh. Nothing is written yet."""
    if mass is not None and density is not None:
        raise ValueError("Pass --mass or --density, not both")
    model, total, notes = build_model(
        triangles,
        name=name,
        mesh_name=mesh_name,
        factor=UNITS[units] * scale,
        file_unit=file_unit,
        mass=mass,
        density=density,
        collision=collision,
    )
    if strict and notes:
        raise ExportError(
            diagnostics=tuple(replace(n, severity="error") for n in notes)
        )
    data = render(model, fmt, name, notes)
    files = {out: data, out.parent / MESH_DIR / mesh_name: mesh_bytes}
    return Forged(files, tuple(notes), model, out, total, f"{MESH_DIR}/{mesh_name}")


def _refuse_overwrite(files: dict[Path, bytes], force: bool) -> None:
    mesh_dir = next(p.parent for p in files if p.parent.name == MESH_DIR)
    if mesh_dir.is_symlink():
        raise ExportError(f"The mesh directory is a symbolic link: {mesh_dir}")
    if force:
        return
    for path, data in files.items():
        if path.exists() and (path.is_dir() or path.read_bytes() != data):
            raise ExportError(f"{path} exists and differs; pass --force to replace it")


def _publish(files: dict[Path, bytes], base: Path, destination: Path) -> None:
    """Write ``files`` (under ``base``) under ``destination``, one folder at a time.

    The mesh goes first, so a failure never leaves a robot pointing at nothing.
    """
    by_folder: dict[Path, dict[Path, bytes]] = {}
    for path, data in files.items():
        target = destination / path.relative_to(base)
        by_folder.setdefault(target.parent, {})[target] = data
    for folder in sorted(by_folder, key=lambda p: p.name != MESH_DIR):
        write_artifacts(by_folder[folder])


def write(forged: Forged, fmt: Format, *, force: bool) -> None:
    """Check the output in a scratch folder, then write it."""
    _refuse_overwrite(forged.files, force)
    base = forged.out.parent
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        _publish(forged.files, base, root)
        check_output(forged, fmt, root)
    _publish(forged.files, base, base)
