"""Read a bounded, pre-expanded URDF into Kinforge's analysis model."""

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from hashlib import sha256
from io import BytesIO
from os import PathLike
from pathlib import Path
from typing import cast
from xml.etree.ElementTree import Element, ParseError  # nosec B405

from defusedxml.common import DefusedXmlException  # type: ignore[import-untyped]
from defusedxml.ElementTree import parse  # type: ignore[import-untyped]

from kinforge.compiler.compiled import CompiledInstance, CompiledModel, InstanceMembers
from kinforge.errors import Diagnostic, SchemaValidationError
from kinforge.model.body import Body, Geometry, geometry_origin
from kinforge.model.frame import Frame
from kinforge.model.inertia import Inertial
from kinforge.model.joint import Joint, JointLimits, JointType
from kinforge.model.pose import Pose, Vec3

_MAX_BYTES = 16 * 1024 * 1024
_XACRO = "{http://www.ros.org/wiki/xacro}"
_UNSUPPORTED = "KF104"
_PARTIAL_JOINTS = {
    "continuous": "it would become a revolute joint with no limits",
    "floating": "it would be left out",
    "planar": "it would be left out",
}
_NUMBER = re.compile(
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[+-]?(?:nan|inf(?:inity)?)",
    re.ASCII | re.IGNORECASE,
)


@dataclass(frozen=True)
class UrdfImport:
    """A validated model with what the reader could not carry over.

    ``diagnostics`` holds every warning, sorted. ``coverage`` is the part of
    it that reports URDF content outside the analysis subset (KF104).
    ``source_sha256`` is the hex digest of the bytes that were parsed.
    """

    model: CompiledModel
    diagnostics: tuple[Diagnostic, ...]
    coverage: tuple[Diagnostic, ...]
    source_sha256: str


def _float(text: str) -> float:
    """Parse an XML decimal; unlike ``float`` this rejects ``1_0`` and padding."""
    if _NUMBER.fullmatch(text) is None:
        raise ValueError(text)
    return float(text)


def _error(path: str, message: str, code: str = "KF103") -> SchemaValidationError:
    return SchemaValidationError(diagnostics=(Diagnostic(path, code, message),))


def _warning(path: str, message: str) -> Diagnostic:
    return Diagnostic(path, _UNSUPPORTED, message, severity="warning")


@dataclass
class _Node:
    """Track consumed XML so omissions can be reported at their source."""

    element: Element
    path: str
    attributes: set[str] = field(default_factory=set)
    children: dict[Element, "_Node"] = field(default_factory=dict)
    omitted: str | None = None

    def _entries(self) -> Iterator[tuple[Element, str]]:
        names = [child.tag.rsplit("}", 1)[-1] for child in self.element]
        counts = Counter(names)
        seen: Counter[str] = Counter()
        for child, name in zip(self.element, names, strict=True):
            seen[name] += 1
            index = (
                f"[{seen[name]}]"
                if counts[name] > 1 or name in {"link", "joint"}
                else ""
            )
            yield child, f"{self.path}/{name}{index}"

    def select(self, tag: str) -> Iterator["_Node"]:
        for child, path in self._entries():
            if child.tag == tag:
                node = _Node(child, path)
                self.children[child] = node
                yield node

    def child(self, tag: str) -> "_Node | None":
        return next(self.select(tag), None)

    def require_child(self, tag: str) -> "_Node":
        node = self.child(tag)
        if node is None:
            raise _error(self.path, f"Expected a <{tag}> element")
        return node

    def attr(self, name: str) -> str | None:
        self.attributes.add(name)
        return self.element.get(name)

    def require_attr(self, name: str) -> str:
        value = self.attr(name)
        if value is None or not value.strip():
            raise _error(
                f"{self.path}/@{name}", f"Expected a nonempty {name} attribute"
            )
        return value

    def warnings(self) -> Iterator[Diagnostic]:
        if self.omitted is not None:
            yield _warning(self.path, self.omitted)
            return
        for name in self.element.attrib.keys() - self.attributes:
            yield _warning(
                f"{self.path}/@{name}", f"Skipped unsupported attribute {name!r}"
            )
        for child, path in self._entries():
            node = self.children.get(child)
            if node is None:
                yield _warning(path, f"Skipped unsupported or additional <{child.tag}>")
            else:
                yield from node.warnings()


def _number(node: _Node, name: str, *, required: bool = False) -> float | None:
    value = node.require_attr(name) if required else node.attr(name)
    if value is None:
        return None
    try:
        return _float(value)
    except ValueError as exc:
        raise _error(
            f"{node.path}/@{name}", f"Expected a number, got {value!r}"
        ) from exc


def _vector(node: _Node, name: str, *, required: bool = False) -> Vec3 | None:
    value = node.require_attr(name) if required else node.attr(name)
    if value is None:
        return None
    try:
        x, y, z = map(_float, value.split())
    except ValueError as exc:
        raise _error(
            f"{node.path}/@{name}", f"Expected three numbers, got {value!r}"
        ) from exc
    return x, y, z


def _placement(appearance: _Node, geom: Geometry) -> Pose | None:
    """The geometry's own ``<origin>``, unless it is exactly Kinforge's rule.

    The rule (a cylinder centred ``length / 2`` up the link's +Z, everything
    else centred) is what a geometry with no origin gets, so an origin that
    equals it loses nothing and is not stored. URDF centres every primitive,
    so a cylinder with no ``<origin>`` is stored with an identity origin.
    """
    node = appearance.child("origin")
    if node is None:
        return Pose(xyz=(0.0, 0.0, 0.0)) if geom.type == "cylinder" else None
    xyz = _vector(node, "xyz")
    rpy = _vector(node, "rpy")
    wanted = geometry_origin(geom) or (0.0, 0.0, 0.0)
    given = (*(xyz or (0.0, 0.0, 0.0)), *(rpy or (0.0, 0.0, 0.0)))
    if all(abs(a - b) <= 1e-9 for a, b in zip(given, (*wanted, 0, 0, 0), strict=True)):
        return None
    return Pose(xyz, rpy)


def _geometry(link: _Node, role: str) -> Geometry | None:
    appearance = link.child(role)
    if appearance is None:
        return None
    geom = _shape(appearance)
    if geom is None:
        return None
    return replace(geom, origin=_placement(appearance, geom))


def _shape(appearance: _Node) -> Geometry | None:
    geometry = appearance.require_child("geometry")
    shape = next(iter(geometry.element), None)
    if shape is None:
        raise _error(geometry.path, "Expected a geometry shape")
    node = geometry.require_child(shape.tag)
    if shape.tag == "box":
        return Geometry("box", size=_vector(node, "size", required=True))
    if shape.tag == "sphere":
        return Geometry("sphere", radius=_number(node, "radius", required=True))
    if shape.tag == "cylinder":
        return Geometry(
            "cylinder",
            radius=_number(node, "radius", required=True),
            length=_number(node, "length", required=True),
        )
    if shape.tag == "mesh":
        return Geometry(
            "mesh", uri=node.require_attr("filename"), scale=_vector(node, "scale")
        )
    node.omitted = f"Skipped unsupported geometry {shape.tag!r}"
    return None


def _mass_properties(
    node: _Node, notes: list[Diagnostic]
) -> tuple[float | None, Inertial | None]:
    mass_node = node.child("mass")
    mass = _number(mass_node, "value", required=True) if mass_node else None
    tensor = node.child("inertia")
    if tensor is None:
        notes.append(
            _warning(node.path, "Missing <inertia>, so only mass was retained")
        )
        return mass, None
    if mass is None:
        raise _error(node.path, "Expected a <mass> element with <inertia>")
    origin = node.child("origin")
    com = Pose(_vector(origin, "xyz"), _vector(origin, "rpy")) if origin else None
    components = {
        name: cast(float, _number(tensor, name, required=True))
        for name in ("ixx", "ixy", "ixz", "iyy", "iyz", "izz")
    }
    inertial = Inertial(
        mass,
        components["ixx"],
        components["iyy"],
        components["izz"],
        components["ixy"],
        components["ixz"],
        components["iyz"],
        com,
    )
    try:
        inertial.validate()
    except ValueError as exc:
        raise _error(tensor.path, str(exc)) from exc
    return mass, inertial


def _body(node: _Node, name: str, notes: list[Diagnostic]) -> Body:
    mass_node = node.child("inertial")
    mass, inertial = _mass_properties(mass_node, notes) if mass_node else (None, None)
    return Body(
        name,
        mass,
        _geometry(node, "visual"),
        _geometry(node, "collision"),
        inertial,
    )


def _joint(
    node: _Node, name: str, notes: list[Diagnostic], allow_partial: bool
) -> Joint | None:
    source_type = node.require_attr("type")
    joint_type: JointType
    if source_type in _PARTIAL_JOINTS and not allow_partial:
        raise _error(
            f"{node.path}/@type",
            f"Joint {name!r} has type {source_type!r}, which is outside the analysis "
            f"subset ({_PARTIAL_JOINTS[source_type]}). Pass allow_partial=True "
            "(--allow-partial) to import anyway, with a KF104 warning",
            _UNSUPPORTED,
        )
    if source_type in ("floating", "planar"):
        node.omitted = f"Skipped unsupported joint type {source_type!r}"
        return None
    if source_type == "continuous":
        joint_type = "revolute"
        notes.append(
            _warning(
                f"{node.path}/@type",
                f"Joint {name!r} is continuous and became a revolute joint "
                "with no position limits",
            )
        )
    elif source_type in ("fixed", "revolute", "prismatic"):
        joint_type = cast(JointType, source_type)
    else:
        raise _error(f"{node.path}/@type", f"Unknown joint type {source_type!r}")

    parent = node.require_child("parent").require_attr("link")
    child = node.require_child("child").require_attr("link")
    origin = node.child("origin")
    pose = Pose(_vector(origin, "xyz"), _vector(origin, "rpy")) if origin else None
    axis_node = node.child("axis")
    axis = _vector(axis_node, "xyz", required=True) if axis_node else None
    if axis is None and joint_type != "fixed":
        axis = (1.0, 0.0, 0.0)

    limits = None
    if source_type in ("revolute", "prismatic"):
        limit = node.child("limit")
        if limit is not None:
            limits = JointLimits(
                _number(limit, "lower"),
                _number(limit, "upper"),
                _number(limit, "effort"),
                _number(limit, "velocity"),
            )
    return Joint(name, joint_type, parent, child, pose, axis, limits)


def _check_name(node: _Node, name: str) -> None:
    """Reject names that would break qualified-name lookup (KF204).

    A single "/" stays legal here: Kinforge's own URDF export writes
    namespace-qualified link names such as "robot1/base".
    """
    if "::" in name or name != name.strip():
        raise _error(f"{node.path}/@name", f"Invalid name {name!r}", code="KF204")


def _named_nodes(root: _Node, tag: str) -> Iterator[tuple[str, _Node]]:
    seen: set[str] = set()
    for node in root.select(tag):
        name = node.require_attr("name")
        _check_name(node, name)
        if name in seen:
            raise _error(f"{node.path}/@name", f"Duplicate {tag} name {name!r}")
        seen.add(name)
        yield name, node


def _restore_frames(
    bare_links: set[str], bodies: dict[str, Body], joints: dict[str, Joint]
) -> dict[str, Frame]:
    incoming = Counter(joint.child for joint in joints.values())
    parents = {joint.parent for joint in joints.values()}
    frames: dict[str, Frame] = {}
    for name, joint in tuple(joints.items()):
        child = joint.child
        if (
            joint.type == "fixed"
            and name == f"{child}__fixed"
            and child in bare_links
            and child not in parents
            and incoming[child] == 1
        ):
            frames[child] = Frame(child, joint.parent, joint.origin)
            del bodies[child], joints[name]
    return frames


def _build_model(
    root: _Node, allow_partial: bool
) -> tuple[CompiledModel, list[Diagnostic]]:
    robot_name = root.require_attr("name")
    _check_name(root, robot_name)
    notes: list[Diagnostic] = []
    links = dict(_named_nodes(root, "link"))
    bodies = {name: _body(node, name, notes) for name, node in links.items()}
    joints = {}
    for name, node in _named_nodes(root, "joint"):
        joint = _joint(node, name, notes, allow_partial)
        if joint is not None:
            joints[name] = joint
    frames = _restore_frames(
        {name for name, node in links.items() if len(node.element) == 0},
        bodies,
        joints,
    )

    model = CompiledModel(bodies, joints, frames, {})
    try:
        roots = sorted(model.graph().roots())
        if not roots:
            raise ValueError("URDF requires at least one rooted link")
        members = InstanceMembers(
            {key: key for key in bodies},
            {key: key for key in joints},
            {key: key for key in frames},
        )
        model.instances[robot_name] = CompiledInstance(
            robot_name, None, roots[0], members=members
        )
        model.validate()
    except ValueError as exc:
        raise _error(root.path, str(exc)) from exc

    warnings = [*root.warnings(), *notes]
    if len(roots) > 1:
        message = f"URDF does not specify relative placements for roots {roots}"
        if not allow_partial:
            raise _error(
                root.path,
                f"{message}. Pass allow_partial=True to import them anyway",
                _UNSUPPORTED,
            )
        warnings.append(_warning(root.path, message))
    return model, sorted(warnings)


def _read_xml(path: Path) -> tuple[Element, str]:
    try:
        with path.open("rb") as source:
            data = source.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES:
            raise _error(
                "/robot", f"URDF exceeds the {_MAX_BYTES}-byte input limit", "KF101"
            )
        tree = parse(
            BytesIO(data), forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
        return cast(Element, tree.getroot()), sha256(data).hexdigest()
    except (OSError, ParseError, DefusedXmlException, LookupError, ValueError) as exc:
        raise _error("/robot", f"Failed to read URDF XML: {exc}", "KF101") from exc


def read_urdf(path: str | PathLike[str], *, allow_partial: bool = False) -> UrdfImport:
    """Read a URDF model with its warnings and the SHA-256 of the source bytes.

    Content outside the analysis subset is an error unless ``allow_partial`` is
    true, in which case a ``KF104`` warning is reported instead: a ``continuous``
    joint (it would become an unlimited revolute joint), a ``floating`` or
    ``planar`` joint (it would be left out), and several root links (URDF gives
    no relative placement between them; the error names the roots). Other
    unsupported elements and attributes are always warnings.
    """
    robot, digest = _read_xml(Path(path))
    for element in robot.iter():
        if element.tag.startswith(_XACRO) or any(
            name.startswith(_XACRO) or "${" in value
            for name, value in element.attrib.items()
        ):
            raise _error("/robot", "Found xacro syntax. Supply pre-expanded URDF")
    if robot.tag != "robot":
        raise _error("/robot", "Expected a <robot> root element")
    model, warnings = _build_model(_Node(robot, "/robot"), allow_partial)
    coverage = tuple(w for w in warnings if w.code == _UNSUPPORTED)
    return UrdfImport(model, tuple(warnings), coverage, digest)
