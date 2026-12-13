"""Offline orthographic overlays of two compiled workcell revisions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import floor, hypot, log10
from typing import Literal
from xml.etree.ElementTree import Element, SubElement, tostring  # nosec B405

from kinforge.compiler.compiled import CompiledModel
from kinforge.compiler.kinematics import StateMode, forward_kinematics
from kinforge.model.pose import Vec3
from kinforge.review.diff import DEFAULT_TOLERANCE

View = Literal["top", "front", "side"]
Identity = tuple[str, str]
Point = tuple[float, float]
VIEWS: dict[View, tuple[int, int]] = {"top": (0, 1), "front": (0, 2), "side": (1, 2)}
WIDTH, HEIGHT = 960, 520
PLOT_CENTER = (308, 276)
PLOT_WIDTH, PLOT_HEIGHT = 520, 290
BASE_COLOR = "#667085"
HEAD_COLOR = "#1366a8"
INK = "#172b42"

# ElementTree escapes markup. Replace control characters that XML cannot encode.
_INVALID_XML = re.compile(
    r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]"
)


def _positions(model: CompiledModel, mode: StateMode) -> dict[Identity, Vec3]:
    world = forward_kinematics(model, mode=mode).world
    return {
        (kind, name): world[name].translation
        for kind, names in (("body", model.bodies), ("frame", model.frames))
        for name in names
    }


@dataclass(frozen=True)
class _Projection:
    axes: tuple[int, int]
    center: Point
    scale: float

    @classmethod
    def fit(cls, axes: tuple[int, int], points: list[Vec3]) -> _Projection:
        horizontal, vertical = axes
        left, right = min(p[horizontal] for p in points), max(
            p[horizontal] for p in points
        )
        bottom, top = min(p[vertical] for p in points), max(p[vertical] for p in points)
        width, height = right - left, top - bottom
        scale = min(PLOT_WIDTH / max(width, 0.001), PLOT_HEIGHT / max(height, 0.001))
        return cls(axes, (left + width / 2, bottom + height / 2), scale)

    def point(self, position: Vec3) -> Point:
        horizontal, vertical = self.axes
        u, v = self.center
        x, y = PLOT_CENTER
        return (
            x + (position[horizontal] - u) * self.scale,
            y - (position[vertical] - v) * self.scale,
        )


def _line(parent: Element, start: Point, end: Point, **attributes: str) -> Element:
    x1, y1 = start
    x2, y2 = end
    return SubElement(
        parent,
        "line",
        {
            "x1": f"{x1:.3f}",
            "y1": f"{y1:.3f}",
            "x2": f"{x2:.3f}",
            "y2": f"{y2:.3f}",
            **attributes,
        },
    )


def _text(parent: Element, xy: Point, value: str, **attributes: str) -> Element:
    x, y = xy
    node = SubElement(parent, "text", {"x": f"{x:.3f}", "y": f"{y:.3f}", **attributes})
    node.text = _INVALID_XML.sub("\ufffd", value)
    return node


def _axes_and_scale(root: Element, projection: _Projection) -> None:
    horizontal, vertical = ("XYZ"[index] for index in projection.axes)
    guide = SubElement(root, "g", id="axes-and-scale", fill=INK)
    _line(guide, (48, 472), (79, 472), stroke=INK)
    _line(guide, (48, 472), (48, 441), stroke=INK)
    _text(guide, (85, 476), f"+{horizontal}", **{"font-size": "12"})
    _text(guide, (38, 435), f"+{vertical}", **{"font-size": "12"})

    # Use a round distance that fits within 100 pixels at the common scale.
    maximum = 100 / projection.scale
    decade = 10.0 ** floor(log10(maximum))
    length = decade * (
        5 if 5 * decade <= maximum else 2 if 2 * decade <= maximum else 1
    )
    end = 560.0
    start = end - length * projection.scale
    _line(guide, (start, 472), (end, 472), stroke=INK, **{"stroke-width": "2"})
    for x in (start, end):
        _line(guide, (x, 467), (x, 477), stroke=INK)
    _text(
        guide,
        ((start + end) / 2, 495),
        f"{length * 1000:g} mm",
        **{"font-size": "12", "text-anchor": "middle"},
    )


def _revision(
    root: Element,
    model: CompiledModel,
    positions: dict[Identity, Vec3],
    projection: _Projection,
    *,
    base: bool,
) -> None:
    revision = "base" if base else "head"
    color = BASE_COLOR if base else HEAD_COLOR
    group = SubElement(root, "g", id=revision, stroke=color)
    edges = SubElement(group, "g", {"stroke-width": "2", "class": "joints"})
    if base:
        edges.set("stroke-dasharray", "6 4")
    for name, joint in sorted(model.joints.items()):
        _line(
            edges,
            projection.point(positions["body", joint.parent]),
            projection.point(positions["body", joint.child]),
            **{"data-name": _INVALID_XML.sub("\ufffd", name)},
        )

    markers = SubElement(
        group, "g", {"fill": "none" if base else color, "class": "markers"}
    )
    for (kind, name), position in sorted(positions.items()):
        x, y = projection.point(position)
        # The base outline extends outside the head marker when poses overlap.
        size = (7 if base else 4) if kind == "body" else (9 if base else 6)
        attributes = {"data-kind": kind, "data-name": _INVALID_XML.sub("\ufffd", name)}
        if kind == "body":
            marker = SubElement(
                markers,
                "circle",
                {"cx": f"{x:.3f}", "cy": f"{y:.3f}", "r": str(size), **attributes},
            )
        else:
            diamond = ((x - size, y), (x, y - size), (x + size, y), (x, y + size))
            marker = SubElement(
                markers,
                "polygon",
                {
                    "points": " ".join(f"{px:.3f},{py:.3f}" for px, py in diamond),
                    "fill": "none",
                    "stroke-width": "1.5",
                    **attributes,
                },
            )
        SubElement(marker, "title").text = (
            f"{revision} {kind} {attributes['data-name']} (geometry unavailable in this view)"
        )


def _delta_label(delta: Vec3) -> str:
    components = (
        f"{axis} {distance * 1000:+.6g} mm"
        for axis, distance in zip("XYZ", delta, strict=True)
        if abs(distance) > DEFAULT_TOLERANCE.length
    )
    return ", ".join(components) or f"{hypot(*delta) * 1000:.6g} mm total"


def _movements(
    root: Element,
    base: dict[Identity, Vec3],
    head: dict[Identity, Vec3],
    projection: _Projection,
) -> list[str]:
    lines = SubElement(root, "g", id="displacements", stroke=HEAD_COLOR)
    labels = []
    for identity in sorted(base.keys() & head.keys()):
        a, b = base[identity], head[identity]
        delta = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        if hypot(*delta) > DEFAULT_TOLERANCE.length:
            label = f"{identity[1]}  {_delta_label(delta)}"
            line = _line(
                lines,
                projection.point(a),
                projection.point(b),
                **{"stroke-dasharray": "2 3"},
            )
            SubElement(line, "title").text = _INVALID_XML.sub("\ufffd", label)
            labels.append(label)
    return labels


def _summary(root: Element, labels: list[str]) -> None:
    panel = SubElement(root, "g", id="movement-summary", fill=INK)
    _text(panel, (626, 118), "World displacement", **{"font-weight": "bold"})
    if not labels:
        _text(panel, (626, 149), "No origin displacement.")
        return
    # Preserve a fixed canvas. Dense reports remain available as SVG text.
    spacing = min(23.0, 345 / len(labels))
    for index, label in enumerate(labels):
        _text(
            panel,
            (626, 148 + index * spacing),
            label,
            **{"font-size": f"{min(14, spacing):.2f}"},
        )


def render_svg(
    base_model: CompiledModel,
    head_model: CompiledModel,
    *,
    view: View = "top",
    mode: StateMode = "default",
) -> str:
    """Render both revisions at one scale and label world translation deltas."""
    if view not in VIEWS:
        raise ValueError(f"Unknown view {view!r}; expected top, front or side")
    base, head = _positions(base_model, mode), _positions(head_model, mode)
    projection = _Projection.fit(VIEWS[view], [*base.values(), *head.values()])
    root = Element(
        "svg",
        {
            "xmlns": "http://www.w3.org/2000/svg",
            "width": str(WIDTH),
            "height": str(HEIGHT),
            "viewBox": f"0 0 {WIDTH} {HEIGHT}",
            "role": "img",
            "fill": INK,
            "aria-labelledby": "visual-title visual-desc",
            "font-family": "sans-serif",
            "font-size": "14",
        },
    )
    SubElement(root, "title", id="visual-title").text = (
        f"Workcell comparison, {view} view"
    )
    description = SubElement(root, "desc", id="visual-desc")
    SubElement(root, "rect", width="100%", height="100%", fill="white")
    SubElement(
        root, "rect", x="24", y="100", width="568", height="404", fill="#f4f7fb", rx="8"
    )
    _text(
        root,
        (28, 37),
        f"{view.capitalize()} view · {mode} joint state",
        **{"font-size": "22", "font-weight": "bold"},
    )
    _text(root, (28, 68), "Base grey with dashed joints · Head blue with solid joints")
    _text(root, (626, 68), "Circles mark bodies · Diamonds mark frames")
    _revision(root, base_model, base, projection, base=True)
    labels = _movements(root, base, head, projection)
    _revision(root, head_model, head, projection, base=False)
    _axes_and_scale(root, projection)
    _summary(root, labels)
    _text(root, (626, 495), "Geometry unavailable in this view.", **{"font-size": "12"})
    description.text = _INVALID_XML.sub(
        "\ufffd",
        "Geometry unavailable. "
        + (". ".join(labels) if labels else "No origin displacement."),
    )
    return tostring(root, encoding="unicode") + "\n"
