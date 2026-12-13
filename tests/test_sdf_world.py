"""SDF worlds: independent models, anchoring, placement and repeatable bytes."""

import copy
import json
from math import pi
from pathlib import Path
from xml.etree.ElementTree import tostring  # nosec B405

import pytest
from defusedxml.ElementTree import fromstring

from kinforge import api
from kinforge.cli import main

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "examples" / "dual_arm.json"
MOVED = ROOT / "tests" / "fixtures" / "dual_arm_moved.json"
ROTATED = ROOT / "tests" / "fixtures" / "dual_arm_rotated.json"
PEDESTAL = ROOT / "tests" / "fixtures" / "pedestal_arm.json"


def world(path: Path):
    return fromstring(api.render(api.compile(api.load(path))))


def models(path: Path) -> dict[str, object]:
    return {m.get("name"): m for m in world(path).findall("world/model")}


def without_pose(model) -> bytes:
    """The model's XML with its own placement removed."""
    clone = copy.deepcopy(model)
    clone.remove(clone.find("pose"))
    return tostring(clone)


def test_fixtures_differ_only_in_the_right_placement() -> None:
    base = json.loads(BASELINE.read_text())
    moved = json.loads(MOVED.read_text())
    rotated = json.loads(ROTATED.read_text())
    assert [i["name"] for i in base["instances"]] == ["left_arm", "right"]
    assert moved["instances"][0] == base["instances"][0] == rotated["instances"][0]
    assert moved["instances"][1]["pose"]["rpy"] == base["instances"][1]["pose"]["rpy"]
    assert moved["instances"][1]["pose"]["xyz"] != base["instances"][1]["pose"]["xyz"]
    # Rotation only: the position is untouched.
    assert rotated["instances"][1]["pose"]["xyz"] == base["instances"][1]["pose"]["xyz"]
    assert rotated["instances"][1]["pose"]["rpy"] != base["instances"][1]["pose"]["rpy"]


@pytest.mark.parametrize("variant", [MOVED, ROTATED], ids=["displaced", "rotated"])
def test_only_the_right_model_changes_between_worlds(variant: Path) -> None:
    before, after = models(BASELINE), models(variant)
    assert list(before) == list(after) == ["left_arm", "right"]
    assert tostring(before["left_arm"]) == tostring(after["left_arm"])
    # The right model keeps every link, joint and frame; only its placement moves.
    assert without_pose(before["right"]) == without_pose(after["right"])
    assert tostring(before["right"]) != tostring(after["right"])


def test_displacement_and_rotation_change_different_parts_of_the_placement() -> None:
    def pose(path: Path) -> list[float]:
        text = models(path)["right"].findtext("pose")
        return [float(v) for v in text.split()]

    base, moved, rotated = pose(BASELINE), pose(MOVED), pose(ROTATED)
    assert moved[:3] == pytest.approx([base[0] + 0.25, *base[1:3]])
    assert moved[3:] == pytest.approx(base[3:])
    assert rotated[:3] == pytest.approx(base[:3])
    assert rotated[5] == pytest.approx(pi)
    assert rotated[3:5] == pytest.approx(base[3:5])


@pytest.mark.parametrize("path", [BASELINE, MOVED, ROTATED, PEDESTAL])
def test_a_second_build_has_identical_bytes(path: Path, tmp_path: Path) -> None:
    first, second = tmp_path / "a" / "cell.sdf", tmp_path / "b" / "cell.sdf"
    assert main(["build", str(path), "--out", str(first)]) == 0
    assert main(["build", str(path), "--out", str(second)]) == 0
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes() == api.render(api.compile(api.load(path)))


def test_every_instance_is_its_own_model_with_its_own_members() -> None:
    cell = api.compile(api.load(BASELINE))
    scene = models(BASELINE)
    for name, instance in cell.instances.items():
        members = cell.members_for(name)
        model = scene[name]
        assert {link.get("name") for link in model.findall("link")} == set(
            members.bodies.values()
        ) | set(members.frames.values())
        assert {joint.get("name") for joint in model.findall("joint")} == set(
            members.joints.values()
        ) | {f"{key}__fixed" for key in members.frames.values()}
        assert instance.root_body in members.bodies.values()


# --- anchoring --------------------------------------------------------------------


def test_a_static_articulated_placement_is_anchored_not_frozen() -> None:
    cell = models(PEDESTAL)
    left, right = cell["left_arm"], cell["right"]
    # Not a static model: that would freeze the shoulder. A fixed joint holds the base.
    assert left.findtext("static") == "false"
    anchors = [
        j
        for j in left.findall("joint")
        if j.findtext("parent") == "world" and j.get("type") == "fixed"
    ]
    assert [(a.get("name"), a.findtext("child")) for a in anchors] == [
        ("left/base__fixed", "left/base")
    ]
    shoulder = next(
        j for j in left.findall("joint") if j.get("name") == "left/shoulder"
    )
    assert shoulder.get("type") == "revolute"
    assert (shoulder.findtext("parent"), shoulder.findtext("child")) == (
        "left/base",
        "left/arm_link",
    )
    # The unanchored instance and its joints are exactly as before.
    assert right.findtext("static") == "false"
    assert not [j for j in right.findall("joint") if j.findtext("parent") == "world"]


def test_a_static_placement_with_only_fixed_joints_is_a_static_model(tmp_path) -> None:
    data = json.loads(PEDESTAL.read_text())
    for joint in data["model"]["joints"]:
        joint["type"] = "fixed"
        joint.pop("axis", None)
        joint.pop("limits", None)
    for instance in data["instances"]:
        instance.pop("initial_joints", None)
    path = tmp_path / "rigid.json"
    path.write_text(json.dumps(data))
    left = models(path)["left_arm"]
    assert left.findtext("static") == "true"
    assert not [j for j in left.findall("joint") if j.findtext("parent") == "world"]


def test_anchoring_does_not_change_the_other_models_or_the_link_poses() -> None:
    plain, anchored = models(BASELINE), models(PEDESTAL)
    assert tostring(plain["right"]) == tostring(anchored["right"])
    # Same links in the same places; the anchor adds one joint.
    for link in plain["left_arm"].findall("link"):
        twin = next(
            t
            for t in anchored["left_arm"].findall("link")
            if t.get("name") == link.get("name")
        )
        assert tostring(link) == tostring(twin)
    extra = len(anchored["left_arm"].findall("joint")) - len(
        plain["left_arm"].findall("joint")
    )
    assert extra == 1


def test_a_single_anchored_instance_stays_a_bare_model(tmp_path) -> None:
    data = json.loads(PEDESTAL.read_text())
    data["instances"] = data["instances"][:1]
    path = tmp_path / "one.json"
    path.write_text(json.dumps(data))
    scene = fromstring(api.render(api.compile(api.load(path))))
    assert scene.find("world") is None
    model = scene.find("model")
    assert model.findtext("static") == "false"
    assert [j.findtext("parent") for j in model.findall("joint")].count("world") == 1
