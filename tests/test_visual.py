"""Exercise the offline SVG overlay with the dual-arm workcell."""

from dataclasses import replace
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring

from kinforge.compiler.compiled import CompiledModel
from kinforge.model.body import Body
from kinforge.model.pose import Pose
from kinforge.review.diff import compare
from kinforge.review.visual import render_svg

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "examples/dual_arm.json"
MOVED = ROOT / "tests/fixtures/dual_arm_moved.json"
NS = {"s": "http://www.w3.org/2000/svg"}
RIGHT = {"right/base", "right/arm_link", "right/marker", "right/tool0"}
LEFT = {"left/base", "left/arm_link", "left/marker", "left/tool0"}


@pytest.fixture
def revisions() -> tuple[CompiledModel, CompiledModel]:
    """Load both compiled revisions through the semantic diff API."""
    result = compare(BASELINE, MOVED)
    assert result.base is not None and result.head is not None
    assert len(result.changes) == 1
    (change,) = result.changes
    assert (change.identity, change.field, change.before, change.after) == (
        "right",
        "pose/xyz/0",
        2.0,
        2.25,
    )
    return result.base, result.head


@pytest.mark.parametrize(
    "view,axes",
    [("top", {"+X", "+Y"}), ("front", {"+X", "+Z"}), ("side", {"+Y", "+Z"})],
)
def test_overlay_reports_right_only_move(revisions, view, axes):
    """Keep full world displacement labels even for out-of-plane motion."""
    root = fromstring(render_svg(*revisions, view=view))
    assert root.tag == f"{{{NS['s']}}}svg"
    assert (root.attrib["width"], root.attrib["height"]) == ("960", "520")
    panel = root.findall("s:g[@id='movement-summary']/s:text", NS)
    assert panel[0].text == "World displacement"
    assert {label.text for label in panel[1:]} == {f"{key}  X +250 mm" for key in RIGHT}
    description = root.findtext("s:desc", namespaces=NS)
    assert description is not None and "right/tool0  X +250 mm" in description
    assert "left/" not in description
    guides = {
        node.text for node in root.findall("s:g[@id='axes-and-scale']/s:text", NS)
    }
    assert guides >= axes
    (scale,) = guides - axes
    assert scale is not None and scale.endswith(" mm") and float(scale[:-3]) > 0

    base = root.find("s:g[@id='base']", NS)
    head = root.find("s:g[@id='head']", NS)
    assert base is not None and head is not None
    assert base.attrib["stroke"] != head.attrib["stroke"]
    for revision in (base, head):
        markers = revision.findall("s:g[@class='markers']/*", NS)
        assert len(markers) == len(LEFT | RIGHT)
        assert {marker.attrib["data-name"] for marker in markers} == LEFT | RIGHT
        assert len(revision.findall("s:g[@class='markers']/s:circle", NS)) == 4
        assert len(revision.findall("s:g[@class='markers']/s:polygon", NS)) == 4
        assert len(revision.findall("s:g[@class='joints']/s:line", NS)) == 2

    moves = root.findall("s:g[@id='displacements']/s:line", NS)
    assert len(moves) == len(RIGHT)
    for line in moves:
        dx = float(line.attrib["x2"]) - float(line.attrib["x1"])
        assert dx == 0 if view == "side" else dx > 0
        assert line.attrib["y1"] == line.attrib["y2"]


def test_output_is_deterministic_and_self_contained(revisions):
    """Repeat the render and permute compiled dictionaries without drift."""
    base, head = revisions
    svg = render_svg(base, head)
    assert svg.encode("utf-8") == render_svg(base, head).encode("utf-8")
    reordered = replace(
        head,
        bodies=dict(reversed(list(head.bodies.items()))),
        frames=dict(reversed(list(head.frames.items()))),
        joints=dict(reversed(list(head.joints.items()))),
    )
    assert render_svg(base, reordered) == svg
    root = fromstring(svg)
    assert "http" not in svg.replace(NS["s"], "")
    assert not any("href" in key for node in root.iter() for key in node.attrib)
    assert "Geometry unavailable" in svg


def test_no_changes(revisions):
    """Draw both revisions and show an explicit empty movement summary."""
    model, _ = revisions
    root = fromstring(render_svg(model, model))
    assert root.findall("s:g[@id='displacements']/s:line", NS) == []
    panel = root.findall("s:g[@id='movement-summary']/s:text", NS)
    assert [node.text for node in panel] == [
        "World displacement",
        "No origin displacement.",
    ]


def test_state_mode_changes_projected_frame(revisions):
    """Use the selected joint state for origins attached off the joint axis."""
    model, _ = revisions
    key = "left/tool0"
    frame = replace(model.frames[key], pose=Pose(xyz=(0.2, 0, 0.2)))
    head = replace(model, frames={**model.frames, key: frame})

    def movement(mode):
        root = fromstring(render_svg(model, head, mode=mode))
        return root.findall("s:g[@id='movement-summary']/s:text", NS)[1].text

    assert movement("default") == f"{key}  Y +200 mm"
    assert movement("zero") == f"{key}  X +200 mm"


def test_names_are_escaped_and_coincident_origins_fit():
    """Serialize source names as text and fit a workcell with one point."""
    key = "<body & link>"
    model = CompiledModel({key: Body(key)}, {}, {}, {})
    root = fromstring(render_svg(model, model))
    markers = root.findall(".//s:circle", NS)
    assert len(markers) == 2
    assert all(marker.attrib["data-name"] == key for marker in markers)
