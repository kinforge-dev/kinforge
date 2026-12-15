"""`kinforge diff` on two SDF files: placements, opaque content, coverage, exit statuses."""

import hashlib
import json
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SDF = ROOT / "tests/fixtures/native/sdf"
BASE, ASSET, MOVED, UNRESOLVED = (
    SDF / name / "world.sdf"
    for name in ("base", "asset_changed", "moved", "unresolved")
)


def kinforge(*args, cwd=None):
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", "diff", *map(str, args)],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


def diff_json(*files):
    result = kinforge(*files, "--format", "json")
    return result, json.loads(result.stdout)["diff"] if result.stdout else None


def snapshot(directory):
    return {
        p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(directory.rglob("*"))
        if p.is_file()
    }


def project(tmp_path, world, crate="4.0"):
    """A copy of the base fixture whose world and crate can be rewritten."""
    shutil.copytree(SDF / "base", tmp_path)
    (tmp_path / "world.sdf").write_text(world)
    (tmp_path / "models/crate.sdf").write_text(
        (SDF / "base/models/crate.sdf").read_text().replace("4.0", crate)
    )
    return tmp_path / "world.sdf"


# --- the acceptance rows --------------------------------------------------------------


def test_changed_asset_bytes_at_the_same_placement_is_one_opaque_record():
    result, data = diff_json(BASE, ASSET)
    assert result.returncode == 4 and result.stderr == ""
    (change,) = data["changes"]
    assert (change["kind"], change["identity"], change["field"]) == (
        "model",
        "crate",
        "opaque-content",
    )
    assert change["before"] != change["after"] and len(change["after"]) == 64
    assert data["format"] == "kinforge.native-sdf-diff/1"
    assert data["equivalent"] is False
    # Nothing was invented about the inside: no link, joint, frame or pose change.
    assert {c["kind"] for c in data["changes"]} == {"model"}


def test_a_moved_include_is_a_pose_change_with_units_and_no_content_change():
    result, data = diff_json(BASE, MOVED)
    assert result.returncode == 4
    rows = {(c["field"], c["unit"]): (c["before"], c["after"]) for c in data["changes"]}
    assert rows == {
        ("pose/xyz", "m"): ([1.0, 0.0, 0.25], [1.5, 0.0, 0.25]),
        ("pose/rpy", "rad"): ([0.0, 0.0, 0.0], [0.0, 0.0, 0.5]),
    }


def test_an_include_that_cannot_be_read_on_both_sides_is_partial_and_exits_7():
    result, data = diff_json(UNRESOLVED, UNRESOLVED)
    assert result.returncode == 7
    assert data["changes"] == [] and data["equivalent"] is None
    assert data["coverage"]["base"]["status"] == "partial"
    assert data["coverage"]["base"]["diagnostics"][0]["code"] == "KF119"
    text = kinforge(UNRESOLVED, UNRESOLVED)
    assert text.returncode == 7 and "No visible changes." in text.stdout
    assert "equivalence is unproven" in text.stdout and "No changes." not in text.stdout


def test_identical_complete_files_are_the_only_clean_pass():
    result, data = diff_json(BASE, BASE)
    assert result.returncode == 0 and data["equivalent"] is True
    assert data["coverage"]["head"]["status"] == "complete"
    assert "No changes." in kinforge(BASE, BASE).stdout


def test_a_changed_side_that_is_also_partial_reports_the_change_first():
    result, data = diff_json(BASE, UNRESOLVED)
    assert result.returncode == 4 and data["equivalent"] is False
    assert data["coverage"]["head"]["status"] == "partial"
    # The unread include has no names to compare, so nothing is reported as removed.
    assert {c["kind"] for c in data["changes"]} == {"model"}


# --- placements and opaque elements ---------------------------------------------------


def test_placements_are_matched_by_name_and_added_or_removed(tmp_path):
    world = (SDF / "base/world.sdf").read_text()
    head = project(
        tmp_path / "head",
        world.replace('<model name="marker">', '<model name="beacon">'),
    )
    result, data = diff_json(BASE, head)
    assert {(c["identity"], c["op"]) for c in data["changes"]} == {
        ("marker", "remove"),
        ("beacon", "add"),
    }


def test_a_reformatted_inline_model_is_not_a_change(tmp_path):
    world = (SDF / "base/world.sdf").read_text()
    reformatted = world.replace(
        '<link name="post">', "<!-- note -->\n<link   name='post'>"
    )
    head = project(tmp_path / "head", reformatted)
    result, data = diff_json(BASE, head)
    assert result.returncode == 0 and data["changes"] == []


def test_an_edit_inside_an_inline_model_is_one_opaque_record_plus_visible_names(
    tmp_path,
):
    world = (SDF / "base/world.sdf").read_text()
    edited = world.replace("<size>0.1 0.1 1</size>", "<size>0.2 0.1 1</size>")
    result, data = diff_json(BASE, project(tmp_path / "a", edited))
    (change,) = data["changes"]
    assert (change["identity"], change["field"]) == ("marker", "opaque-content")
    added = world.replace("</model>", '<link name="arm"/></model>')
    result, data = diff_json(BASE, project(tmp_path / "b", added))
    assert {(c["kind"], c["identity"], c["op"]) for c in data["changes"]} == {
        ("link", "marker/arm", "add"),
        ("model", "marker", "change"),
    }


def test_a_world_level_element_is_compared_by_digest_too(tmp_path):
    world = (SDF / "base/world.sdf").read_text()
    head = project(tmp_path / "head", world.replace("0 0 -1", "0 0 -2"))
    result, data = diff_json(BASE, head)
    (change,) = data["changes"]
    assert (change["kind"], change["identity"], change["field"]) == (
        "element",
        "light[sun]",
        "opaque-content",
    )


def test_a_model_file_is_one_placement(tmp_path):
    base = SDF / "base/models/crate.sdf"
    head = tmp_path / "crate.sdf"
    head.write_text(base.read_text().replace("<mass>4.0</mass>", "<mass>6.0</mass>"))
    result, data = diff_json(base, head)
    (change,) = data["changes"]
    assert (change["identity"], change["field"]) == ("crate", "opaque-content")


# --- safety ---------------------------------------------------------------------------


def test_nothing_is_written_and_out_writes_only_the_report(tmp_path):
    work = tmp_path / "work"
    shutil.copytree(SDF, work)
    before = snapshot(work)
    kinforge(work / "base/world.sdf", work / "asset_changed/world.sdf", cwd=tmp_path)
    assert snapshot(work) == before and not list(tmp_path.glob("*.json"))
    report = tmp_path / "report.txt"
    kinforge(work / "base/world.sdf", work / "moved/world.sdf", "--out", report)
    assert report.read_text().startswith("Kinforge diff:") and snapshot(work) == before


@pytest.mark.parametrize(
    "text",
    [
        '<!DOCTYPE x [<!ENTITY a "b">]><sdf><world name="w"/></sdf>',
        "<sdf><world name='w'>",
        "<root/>",
        "<sdf/>",
        "<sdf><world name='w'/><model name='m'/></sdf>",
        "<sdf><world name='w'><model/></world></sdf>",
        "<sdf><world name='w'><model name='a'/><model name='a'/></world></sdf>",
        "<sdf><world name='w'>" + "<x>" * 5000 + "</x>" * 5000 + "</world></sdf>",
    ],
    ids=[
        "entity",
        "truncated",
        "wrong-root",
        "empty",
        "world-and-model",
        "no-name",
        "duplicate",
        "deep",
    ],
)
def test_hostile_files_are_a_controlled_exit_1_naming_the_side(tmp_path, text):
    bad = tmp_path / "bad.sdf"
    bad.write_text(text)
    for args, side in (((bad, BASE), "base"), ((BASE, bad), "head")):
        result = kinforge(*args)
        assert result.returncode == 1 and "Traceback" not in result.stderr
        assert "KF117" in result.stderr and side in result.stderr


def test_an_include_outside_the_directory_is_not_followed(tmp_path):
    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "m.sdf").write_text(
        '<sdf><model name="s"><link name="l"/></model></sdf>'
    )
    doc = tmp_path / "doc"
    shutil.copytree(SDF / "base", doc)
    (doc / "world.sdf").write_text(
        (SDF / "base/world.sdf")
        .read_text()
        .replace("models/crate.sdf", "../secret/m.sdf")
    )
    result, data = diff_json(doc / "world.sdf", doc / "world.sdf")
    assert result.returncode == 7 and data["coverage"]["base"]["status"] == "partial"
    assert (
        "escapes the document directory"
        in data["coverage"]["base"]["diagnostics"][0]["message"]
    )


def test_formats_must_agree_or_be_named(tmp_path):
    result = kinforge(BASE, ROOT / "examples/simple_arm.json")
    assert result.returncode == 2 and "same format" in result.stderr
    shutil.copytree(SDF / "base", tmp_path / "w")
    renamed = tmp_path / "w/world.txt"
    (tmp_path / "w/world.sdf").rename(renamed)
    assert kinforge(renamed, renamed, "--from", "sdf").returncode == 0


# --- the same behaviour in process (counted by coverage) -------------------------------


def test_in_process_compare_covers_the_acceptance_rows(tmp_path):
    from kinforge.cli import main
    from kinforge.review.diff import ComparisonInputError
    from kinforge.review.native_sdf import compare_sdf

    asset = compare_sdf(BASE, ASSET)
    assert [(c.kind, c.identity, c.field) for c in asset.changes] == [
        ("model", "crate", "opaque-content")
    ]
    moved = compare_sdf(BASE, MOVED)
    assert {c.field for c in moved.changes} == {"pose/xyz", "pose/rpy"}
    partial = compare_sdf(UNRESOLVED, UNRESOLVED)
    assert partial.equivalent is None and not partial.changes
    assert compare_sdf(BASE, BASE).equivalent is True
    mixed = compare_sdf(BASE, UNRESOLVED)
    assert mixed.equivalent is False and {c.kind for c in mixed.changes} == {"model"}

    world = (SDF / "base/world.sdf").read_text()
    shapes = {
        "kind": world.replace("</world>", "<model name='crate2'/></world>"),
        "plugin": world.replace("</world>", "<plugin name='p' filename='x'/></world>"),
        "twins": world.replace(
            "</world>",
            "<plugin name='p' filename='x'/><plugin name='p' filename='x'/></world>",
        ),
        "frames": world.replace(
            '<link name="post">',
            '<frame name="f"/><joint name="j" type="fixed"/><link name="post">',
        ),
        "pose-text": world.replace("0 0 1 0 0 0", "0 0 1 0 0 0 1"),
        "relative": world.replace(
            "<pose>0 0 1 0 0 0</pose>", "<pose relative_to='crate'>0 0 1 0 0 0</pose>"
        ),
        "nopose-include": world.replace("<pose>1 0 0.25 0 0 0</pose>", ""),
    }
    for name, text in shapes.items():
        head = project(tmp_path / name, text)
        result = compare_sdf(BASE, head)
        assert result.changes, name
    twice = compare_sdf(
        project(tmp_path / "t1", shapes["twins"]),
        project(tmp_path / "t2", shapes["twins"]),
    )
    assert twice.equivalent is True

    bad = tmp_path / "bad.sdf"
    bad.write_text("<sdf><world name='w'><include/></world></sdf>")
    with pytest.raises(ComparisonInputError):
        compare_sdf(bad, BASE)
    bad.write_text(
        "<sdf><world name='w'><include><uri>nope.sdf</uri></include></world></sdf>"
    )
    with pytest.raises(ComparisonInputError):
        compare_sdf(BASE, bad)
    missing = tmp_path / "missing.sdf"
    with pytest.raises(ComparisonInputError):
        compare_sdf(missing, BASE)

    assert main(["diff", str(BASE), str(ASSET), "--format", "json"]) == 4
    assert main(["diff", str(UNRESOLVED), str(UNRESOLVED)]) == 7
    assert main(["diff", str(BASE), str(BASE), "--format", "markdown"]) == 0


# --- bounds: a small world must not cost hours ---------------------------------------


def bomb(tmp_path, includes, links=3000, name="bomb"):
    """A world of ``includes`` includes of one model with ``links`` links."""
    root = tmp_path / name
    (root / "models").mkdir(parents=True)
    body = "".join(f"<link name='l{i}'/>" for i in range(links))
    (root / "models/big.sdf").write_text(
        f"<sdf version='1.8'><model name='big'>{body}</model></sdf>"
    )
    refs = "".join(
        f"<include><uri>models/big.sdf</uri><name>m{i}</name></include>"
        for i in range(includes)
    )
    (root / "world.sdf").write_text(
        f"<sdf version='1.8'><world name='w'>{refs}</world></sdf>"
    )
    return root / "world.sdf"


def test_a_fan_out_of_includes_reads_each_file_once(tmp_path, monkeypatch):
    import time

    from kinforge.importers import sdf_model, sdf_world

    reads = []
    original = sdf_model._bytes

    def counting(file, rel, limits):
        reads.append(rel)
        return original(file, rel, limits)

    monkeypatch.setattr(sdf_model, "_bytes", counting)
    monkeypatch.setattr(sdf_world, "_bytes", counting)
    world = bomb(tmp_path, 2000)
    started = time.perf_counter()
    info = sdf_world.read_sdf_file(world)
    elapsed = time.perf_counter() - started
    assert len(info.placements) == 2000
    assert sorted(reads) == ["models/big.sdf", "world.sdf"]  # the model once
    assert elapsed < 5  # 2000 parses of this model took minutes before the cache


def test_the_include_count_is_capped_with_a_located_kf117(tmp_path):
    from kinforge.limits import Limits
    from kinforge.review.diff import ComparisonInputError
    from kinforge.review.native_sdf import compare_sdf

    world = bomb(tmp_path, 12, links=2)
    compare_sdf(world, world, limits=Limits(max_instances=12))
    with pytest.raises(ComparisonInputError) as caught:
        compare_sdf(world, world, limits=Limits(max_instances=11))
    (issue,) = caught.value.diagnostics
    assert issue.code == "KF117" and "more than 11 <include>" in issue.message


def test_nested_fan_out_is_counted_and_names_the_chain(tmp_path):
    from kinforge.errors import SchemaValidationError
    from kinforge.importers.sdf_model import read_sdf_model
    from kinforge.limits import Limits

    root = tmp_path / "nest"
    root.mkdir()
    (root / "leaf.sdf").write_text(
        "<sdf><model name='leaf'><link name='l'/></model></sdf>"
    )
    many = "<include><uri>leaf.sdf</uri></include>" * 50
    (root / "mid.sdf").write_text(f"<sdf><model name='mid'>{many}</model></sdf>")
    (root / "top.sdf").write_text(
        "<sdf><model name='top'><include><uri>mid.sdf</uri></include></model></sdf>"
    )
    assert (
        read_sdf_model(root / "top.sdf", limits=Limits(max_instances=51)).name == "top"
    )
    with pytest.raises(SchemaValidationError) as caught:
        read_sdf_model(root / "top.sdf", limits=Limits(max_instances=40))
    message = caught.value.diagnostics[0].message
    assert caught.value.diagnostics[0].code == "KF117"
    assert "top.sdf -> mid.sdf" in message and "include chain" in message


def test_the_total_bytes_across_distinct_files_are_capped(tmp_path):
    from kinforge.limits import Limits
    from kinforge.review.diff import ComparisonInputError
    from kinforge.review.native_sdf import compare_sdf

    root = tmp_path / "bytes"
    (root / "models").mkdir(parents=True)
    refs = ""
    for i in range(10):
        (root / f"models/m{i}.sdf").write_text(
            f"<sdf><model name='m{i}'><link name='l'/></model></sdf>" + " " * 2000
        )
        refs += f"<include><uri>models/m{i}.sdf</uri></include>"
    world = root / "world.sdf"
    world.write_text(f"<sdf><world name='w'>{refs}</world></sdf>")
    compare_sdf(world, world, limits=Limits(max_total_bytes=25_000))
    with pytest.raises(ComparisonInputError) as caught:
        compare_sdf(world, world, limits=Limits(max_total_bytes=15_000))
    assert "exceed 15000 bytes in total" in caught.value.diagnostics[0].message


def test_external_models_share_one_budget_and_parse_a_file_once(tmp_path):
    from kinforge import api
    from kinforge.errors import SchemaValidationError
    from kinforge.limits import Limits

    (tmp_path / "models").mkdir()
    (tmp_path / "models/crate.sdf").write_text(
        "<sdf><model name='crate'><link name='l'/></model></sdf>"
    )
    entries = [
        {"name": f"c{i}", "uri": "models/crate.sdf", "pose": {"xyz": [i, 0, 0]}}
        for i in range(30)
    ]
    path = tmp_path / "w.json"
    path.write_text(
        json.dumps(
            {"version": "1.1", "model": {"bodies": []}, "external_models": entries}
        )
    )
    assert (
        len(api.compile(api.load(path, limits=Limits(max_instances=30))).externals)
        == 30
    )
    with pytest.raises(SchemaValidationError) as caught:
        api.load(path, limits=Limits(max_instances=29))
    assert caught.value.diagnostics[0].code == "KF117"


def test_an_inline_pose_edit_is_one_pose_change_not_an_opaque_one(tmp_path):
    world = (SDF / "base/world.sdf").read_text()
    head = project(
        tmp_path / "moved",
        world.replace("<pose>0 0 1 0 0 0</pose>", "<pose>1 0 1 0 0 0</pose>"),
    )
    result, data = diff_json(BASE, head)
    assert [(c["identity"], c["field"]) for c in data["changes"]] == [
        ("marker", "pose/xyz")
    ]


def test_text_reports_print_short_digests_and_json_keeps_them_whole():
    text = kinforge(BASE, ASSET).stdout
    assert (
        "opaque-content: " in text
        and len(text.split("opaque-content: ")[1].split(" ->")[0]) == 12
    )
    full = diff_json(BASE, ASSET)[1]["changes"][0]
    assert len(full["before"]) == 64


def test_unnamed_world_elements_are_keyed_by_kind_and_occurrence(tmp_path):
    world = (SDF / "base/world.sdf").read_text()
    with_physics = world.replace("<include>", "<physics type='ode'/><include>", 1)
    base = project(tmp_path / "a", with_physics)
    head = project(
        tmp_path / "b", with_physics.replace("<include>", "<scene/><include>", 1)
    )
    result, data = diff_json(base, head)
    assert [(c["kind"], c["identity"], c["op"]) for c in data["changes"]] == [
        ("element", "scene", "add")
    ]
