"""Existing SDF models placed as opaque includes (#56)."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from kinforge import api
from kinforge.cli import main
from kinforge.errors import CompileError, KinforgeError, SchemaValidationError
from kinforge.exporters.capabilities import preflight
from kinforge.importers.sdf_model import MAX_INCLUDE_DEPTH, read_sdf_model
from kinforge.limits import Limits
from kinforge.review.query import resolve_name

CRATE = """<?xml version="1.0"?>
<sdf version="1.8">
  <model name="crate">
    <pose>0 0 0.5 0 0 0</pose>
    <link name="box">
      <collision name="c"><geometry><box><size>1 1 1</size></box></geometry></collision>
      <sensor name="cam" type="camera"/>
    </link>
    <frame name="top"><pose>0 0 0.5 0 0 0</pose></frame>
    <plugin name="p" filename="libplugin.so"/>
  </model>
</sdf>
"""


def sdf(name="crate", body=""):
    return (
        f"<sdf version='1.8'><model name={name!r}><link name='l'/>{body}</model></sdf>"
    )


def world(*externals, instances=None, **extra):
    return {
        "version": "1.1",
        "model": {"bodies": []},
        "external_models": list(externals),
        **({"instances": instances} if instances else {}),
        **extra,
    }


def put(tmp_path, document, files=None, name="world.json"):
    for rel, text in {"models/crate.sdf": CRATE, **(files or {})}.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    path = tmp_path / name
    path.write_text(json.dumps(document))
    return path


def compile_doc(path):
    return api.compile(api.load(path))


def issues(path, stage="load"):
    with pytest.raises(KinforgeError) as caught:
        compile_doc(path)
    return [(d.code, d.pointer) for d in caught.value.diagnostics]


A = {"name": "crate_a", "uri": "models/crate.sdf", "pose": {"xyz": [1, 0, 0]}}
B = {
    "name": "crate_b",
    "uri": "models/crate.sdf",
    "pose": {"xyz": [3, 0, 0], "rpy": [0, 0, 1.5]},
}


# --- placement ----------------------------------------------------------------------


def test_the_same_asset_placed_twice_keeps_its_bytes_and_gets_distinct_includes(
    tmp_path,
):
    path = put(tmp_path, world(B, A))
    source = tmp_path / "models/crate.sdf"
    before = source.read_bytes()
    model = compile_doc(path)
    text = api.render(model, "sdf").decode()
    assert text.index("crate_a") < text.index("crate_b")  # sorted by name
    assert text.count("<include>") == 2
    assert "<uri>models/crate.sdf</uri>" in text
    assert "<pose>1.0 0.0 0.0 0 0 0</pose>" in text
    assert "<pose>3.0 0.0 0.0 0.0 0.0 1.5</pose>" in text
    assert source.read_bytes() == before
    digest = hashlib.sha256(before).hexdigest()
    for external in model.externals.values():
        assert external.files == (("models/crate.sdf", digest),)
    assert api.render(model, "sdf") == api.render(model, "sdf")


def test_an_external_world_has_no_bodies_and_still_builds(tmp_path):
    path = put(tmp_path, world(A))
    out = tmp_path / "out" / "w.sdf"
    assert main(["build", str(path), "--out", str(out)]) == 0
    assert "<uri>../models/crate.sdf</uri>" in out.read_text()  # relative to the output
    same = tmp_path / "w.sdf"
    assert main(["build", str(path), "--out", str(same)]) == 0
    assert "<uri>models/crate.sdf</uri>" in same.read_text()


def test_external_models_stand_beside_instances(tmp_path):
    arm = json.loads(Path("examples/simple_arm.json").read_text())
    doc = {**arm, "version": "1.1", "external_models": [A]}
    path = put(tmp_path, doc)
    text = api.render(compile_doc(path), "sdf").decode()
    assert "<world" in text
    assert text.count("<include>") == 1 and "<model " in text


def test_a_directory_model_reads_its_model_sdf_and_model_uri_stays_in_the_document(
    tmp_path,
):
    files = {"shelf/model.sdf": sdf("shelf"), "shelf/model.config": "<model/>"}
    for uri in ("shelf", "model://shelf", "./shelf/"):
        path = put(tmp_path, world({"name": "s", "uri": uri}), files)
        assert compile_doc(path).externals["s"].path == "shelf/model.sdf"


# --- what is read and what is not ---------------------------------------------------


def test_the_reader_reports_names_anchors_and_what_it_did_not_inspect(tmp_path):
    put(tmp_path, world(A))
    info = read_sdf_model(tmp_path / "models/crate.sdf")
    assert (info.name, info.pose, info.links, info.frames) == (
        "crate",
        "0 0 0.5 0 0 0",
        ("box",),
        ("top",),
    )
    assert info.anchors == ("box", "top")
    assert [(u.kind, u.path) for u in info.uninspected] == [
        ("sensor", "model[crate]/link[box]/sensor[cam]"),
        ("plugin", "model[crate]/plugin[p]"),
    ]


def test_declared_anchors_must_exist(tmp_path):
    path = put(tmp_path, world({**A, "anchors": ["top", "nope"]}))
    assert issues(path) == [("KF117", "/external_models/0/anchors/1")]
    ok = put(tmp_path, world({**A, "anchors": ["top", "box"]}), name="ok.json")
    assert compile_doc(ok).externals["crate_a"].anchors == ("box", "top")


# --- includes -----------------------------------------------------------------------


def test_an_include_cycle_is_a_bounded_error_with_the_chain(tmp_path):
    files = {
        "models/a.sdf": sdf("a", "<include><uri>b.sdf</uri></include>"),
        "models/b.sdf": sdf("b", "<include><uri>a.sdf</uri></include>"),
    }
    path = put(tmp_path, world({"name": "x", "uri": "models/a.sdf"}), files)
    with pytest.raises(SchemaValidationError) as caught:
        api.load(path)
    (issue,) = caught.value.diagnostics
    assert (issue.code, issue.pointer) == ("KF118", "/external_models/0/uri")
    assert "models/a.sdf -> models/b.sdf -> models/a.sdf" in issue.message


def test_a_self_include_and_a_chain_deeper_than_the_limit_are_kf118(tmp_path):
    files = {"models/s.sdf": sdf("s", "<include><uri>s.sdf</uri></include>")}
    for n in range(MAX_INCLUDE_DEPTH + 2):
        files[f"models/c{n}.sdf"] = sdf(
            f"c{n}", f"<include><uri>c{n + 1}.sdf</uri></include>"
        )
    files[f"models/c{MAX_INCLUDE_DEPTH + 2}.sdf"] = sdf("end")
    for uri, words in (
        ("models/s.sdf", "includes itself"),
        ("models/c0.sdf", "nests more than"),
    ):
        path = put(tmp_path, world({"name": "x", "uri": uri}), files)
        with pytest.raises(SchemaValidationError) as caught:
            api.load(path)
        assert caught.value.diagnostics[0].code == "KF118"
        assert words in caught.value.diagnostics[0].message


def test_a_nested_include_is_followed_for_its_names_and_hashed(tmp_path):
    files = {
        "models/outer.sdf": sdf(
            "outer", "<include><uri>inner.sdf</uri><name>in</name></include>"
        ),
        "models/inner.sdf": sdf("inner", '<plugin name="q" filename="q"/>'),
    }
    path = put(tmp_path, world({"name": "x", "uri": "models/outer.sdf"}), files)
    external = compile_doc(path).externals["x"]
    assert [name for name, _ in external.files] == [
        "models/outer.sdf",
        "models/inner.sdf",
    ]
    assert (
        "plugin",
        "model[outer]/include[in]/model[inner]/plugin[q]",
        "",
    ) in external.uninspected


def test_includes_that_leave_the_directory_or_the_machine_are_recorded_not_followed(
    tmp_path,
):
    outside = tmp_path / "secret"
    outside.mkdir()
    (outside / "m.sdf").write_text(sdf("secret"))
    doc_dir = tmp_path / "doc"
    body = "".join(
        f"<include><uri>{u}</uri></include>"
        for u in (
            "../secret/m.sdf",
            "http://example.com/m",
            "https://fuel.example/x",
            "model://elsewhere",
        )
    )
    path = put(
        doc_dir,
        world({"name": "x", "uri": "models/o.sdf"}),
        {"models/o.sdf": sdf("o", body)},
    )
    external = compile_doc(path).externals["x"]
    assert [name for name, _ in external.files] == [
        "models/o.sdf"
    ]  # nothing outside was read
    kinds = [(kind, detail) for kind, _, detail in external.uninspected]
    assert len(kinds) == 4 and all(
        kind == "include" and "not followed" in d for kind, d in kinds
    )


# --- resolving the document's own references ----------------------------------------


@pytest.mark.parametrize(
    "uri,code",
    [
        ("models/missing.sdf", "KF106"),
        ("model://nothing", "KF106"),
        ("../outside.sdf", "KF107"),
        ("/etc/passwd", "KF108"),
        ("http://example.com/m.sdf", "KF109"),
        ("https://fuel.gazebosim.org/1.0/a/models/b", "KF109"),
        ("package://pkg/m.sdf", "KF109"),
    ],
)
def test_unusable_uris_are_located_diagnostics(tmp_path, uri, code):
    (tmp_path.parent / "outside.sdf").write_text(sdf("o"))
    path = put(tmp_path, world({"name": "x", "uri": uri}))
    assert issues(path) == [(code, "/external_models/0/uri")]


def test_a_symlink_out_of_the_directory_is_refused(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "m.sdf").write_text(sdf("o"))
    doc = tmp_path / "doc"
    doc.mkdir()
    os.symlink(outside / "m.sdf", doc / "link.sdf")
    path = put(doc, world({"name": "x", "uri": "link.sdf"}))
    assert issues(path) == [("KF107", "/external_models/0/uri")]


def test_a_document_loaded_without_a_directory_says_so():
    from kinforge.parser.loader import parse_object

    with pytest.raises(SchemaValidationError) as caught:
        parse_object(world(A))
    assert caught.value.diagnostics[0].code == "KF106"


# --- hostile files ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '<!DOCTYPE x [<!ENTITY a "b">]><sdf><model name="a"/></sdf>',
        '<!DOCTYPE x SYSTEM "http://example.com/x.dtd"><sdf><model name="a"/></sdf>',
        "<sdf><model name='a'>",
        "",
        "not xml",
        "<root/>",
        "<sdf><world name='w'/></sdf>",
        "<sdf><model name='a'/><model name='b'/></sdf>",
        "<sdf><model name='a'/><light name='l'/></sdf>",
        "<sdf><model/></sdf>",
        "<sdf></sdf>",
        "<sdf><model name='a'>" + "<x>" * 5000 + "</x>" * 5000 + "</model></sdf>",
        "<sdf><model name='a'>" + "<x/>" * 250_000 + "</model></sdf>",
    ],
    ids=[
        "entity",
        "external-dtd",
        "truncated",
        "empty",
        "not-xml",
        "wrong-root",
        "world-file",
        "two-models",
        "light-beside-model",
        "no-name",
        "no-model",
        "deep",
        "huge",
    ],
)
def test_hostile_or_wrong_files_are_kf117_without_a_traceback(tmp_path, text):
    path = put(
        tmp_path,
        world({"name": "x", "uri": "models/bad.sdf"}),
        {"models/bad.sdf": text},
    )
    assert issues(path) == [("KF117", "/external_models/0/uri")]


def test_the_size_cap_applies(tmp_path):
    path = put(tmp_path, world(A))
    with pytest.raises(SchemaValidationError) as caught:
        api.load(path, limits=Limits(max_input_bytes=300))
    assert caught.value.diagnostics[0].code == "KF117"
    assert "exceed" in caught.value.diagnostics[0].message


def test_a_billion_laughs_file_never_expands(tmp_path):
    laughs = '<!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><sdf><model name="m"/></sdf>'
    path = put(
        tmp_path, world({"name": "x", "uri": "models/l.sdf"}), {"models/l.sdf": laughs}
    )
    assert issues(path) == [("KF117", "/external_models/0/uri")]


# --- names --------------------------------------------------------------------------


def test_placement_names_must_be_distinct_and_valid(tmp_path):
    arm = json.loads(Path("examples/simple_arm.json").read_text())
    clash = {
        **arm,
        "version": "1.1",
        "external_models": [{**A, "name": arm["instances"][0]["name"]}],
    }
    assert issues(put(tmp_path, clash)) == [("KF301", "/external_models/0/name")]
    twice = world(A, {**B, "name": "crate_a"})
    assert issues(put(tmp_path, twice, name="t.json")) == [
        ("KF301", "/external_models/1/name")
    ]
    bad = world({**A, "name": "a/b"})
    assert issues(put(tmp_path, bad, name="b.json")) == [
        ("KF204", "/external_models/0/name")
    ]


def test_a_repeat_copy_name_that_collides_is_kf301(tmp_path):
    arm = json.loads(Path("examples/simple_arm.json").read_text())
    name = arm["instances"][0]["name"]
    doc = {**arm, "version": "1.1", "external_models": [{**A, "name": f"{name}_0001"}]}
    doc["instances"][0]["repeat"] = {"count": 2, "spacing": [1, 0, 0]}
    assert issues(put(tmp_path, doc)) == [("KF301", "/external_models/0/name")]


def test_older_versions_reject_the_field(tmp_path):
    doc = world(A)
    doc["version"] = "1.0"
    assert issues(put(tmp_path, doc))[0][0] == "KF103"


# --- queries, reports and URDF ------------------------------------------------------


def test_a_query_into_an_external_model_is_refused_with_the_alternatives(tmp_path):
    model = compile_doc(put(tmp_path, world({**A, "anchors": ["top"]})))
    for name in ("crate_a/box", "crate_a/top"):
        with pytest.raises(CompileError) as caught:
            resolve_name(model, name, "pose")
        (issue,) = caught.value.diagnostics
        assert issue.code == "KF208" and issue.pointer == "/external_models/0"
        assert "does not inspect" in issue.message
        assert "xyz (1.0, 0.0, 0.0)" in issue.remedy and "anchors: top" in issue.remedy


def test_the_preflight_lists_what_is_not_inspected_and_urdf_leaves_externals_out(
    tmp_path,
):
    arm = json.loads(Path("examples/simple_arm.json").read_text())
    model = compile_doc(
        put(tmp_path, {**arm, "version": "1.1", "external_models": [A]})
    )
    (sdf_note,) = [d for d in preflight(model, "sdf") if d.code == "KF415"]
    assert "1 plugin, 1 sensor" in sdf_note.message and sdf_note.severity == "warning"
    (urdf_note,) = [d for d in preflight(model, "urdf") if d.code == "KF415"]
    assert "left out" in urdf_note.message
    assert b"crate" not in api.render(model, "urdf")


def test_the_cli_rejects_a_bad_external_cleanly(tmp_path, capsys):
    path = put(tmp_path, world({"name": "x", "uri": "models/missing.sdf"}))
    out = tmp_path / "o.sdf"
    assert main(["build", str(path), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "KF106" in err and "Traceback" not in err and not out.exists()


def test_diff_reports_a_moved_external_and_an_edited_asset(tmp_path):
    from kinforge.review.diff import compare

    base_dir, head_dir = tmp_path / "base", tmp_path / "head"
    base = put(base_dir, world(A))
    moved = {**A, "pose": {"xyz": [2, 0, 0]}}
    head = put(head_dir, world(moved), {"models/crate.sdf": CRATE + "<!-- edited -->"})
    report = compare(base, head)
    changes = {(c.kind, c.identity, c.field) for c in report.changes}
    assert ("external", "crate_a", "pose/xyz/0") in changes
    assert ("external", "crate_a", "sha256") in changes
    added = put(head_dir, world(moved, B), name="more.json")
    assert any(
        c.op == "add" and c.identity == "crate_b" for c in compare(base, added).changes
    )
