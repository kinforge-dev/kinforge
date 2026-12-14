"""Resource limits: each bound at its value and one past it, and the CLI rows of #61."""

import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge import api
from kinforge.cli import main
from kinforge.errors import (
    CompileError,
    Diagnostic,
    KinforgeError,
    SchemaValidationError,
)
from kinforge.limits import DEFAULT_LIMITS, Limits
from kinforge.parser.loader import load_document, read_object

ROOT = Path(__file__).resolve().parents[1]


def write(tmp_path, text, name="in.json"):
    path = tmp_path / name
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    return path


def rejects(path, limits=DEFAULT_LIMITS):
    with pytest.raises(SchemaValidationError) as caught:
        read_object(path, limits)
    (issue,) = caught.value.diagnostics
    return issue


def fleet(count, joints=True):
    """``count`` placements of an assembly with two bodies and one joint (3 entities)."""
    model = {
        "bodies": [{"name": "base", "mass": 1.0}, {"name": "arm", "mass": 1.0}],
        "joints": (
            [
                {
                    "name": "j",
                    "type": "fixed",
                    "parent": "base",
                    "child": "arm",
                }
            ]
            if joints
            else []
        ),
    }
    return {
        "version": "0.1",
        "model": model,
        "assemblies": [
            {
                "name": "a",
                "root": "base",
                "bodies": ["base", "arm"],
                "joints": ["j"] if joints else [],
            }
        ],
        "instances": [{"name": f"i{k}", "assembly": "a"} for k in range(count)],
    }


# --- the Limits value ----------------------------------------------------------------


def test_defaults_are_the_documented_values():
    assert DEFAULT_LIMITS == Limits(
        max_input_bytes=16 * 1024 * 1024,
        max_depth=64,
        max_int_digits=4300,
        max_array_items=100_000,
        max_instances=10_000,
        max_entities=1_000_000,
        max_diagnostics=100,
    )


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, "9"])
def test_a_limit_must_be_a_positive_integer(bad):
    with pytest.raises(ValueError, match="max_depth"):
        Limits(max_depth=bad)


# --- reading: the bound and one past it ----------------------------------------------


def test_input_size(tmp_path):
    body = b'{"a": 1}'
    path = write(tmp_path, body)
    assert read_object(path, Limits(max_input_bytes=len(body))) == {"a": 1}
    issue = rejects(path, Limits(max_input_bytes=len(body) - 1))
    assert issue.code == "KF101" and str(len(body)) in issue.message


def test_nesting_depth(tmp_path):
    def nested(depth):  # the object is depth 1, then depth - 1 arrays
        return write(tmp_path, '{"a":' + "[" * (depth - 1) + "]" * (depth - 1) + "}")

    assert read_object(nested(5), Limits(max_depth=5))
    issue = rejects(nested(6), Limits(max_depth=5))
    assert (
        issue.code == "KF101" and "nesting depth exceeds maximum (5)" in issue.message
    )


def test_integer_digits(tmp_path):
    assert read_object(write(tmp_path, '{"a": -1234}'), Limits(max_int_digits=4))
    issue = rejects(write(tmp_path, '{"a": 12345}'), Limits(max_int_digits=4))
    assert issue.code == "KF101" and "5 digits" in issue.message


def test_array_items_name_the_array(tmp_path):
    ok = write(tmp_path, '{"a": [[1, 2], [1, 2, 3]]}')
    assert read_object(ok, Limits(max_array_items=3))
    issue = rejects(ok, Limits(max_array_items=2))
    assert (issue.code, issue.pointer) == ("KF101", "/a/1")
    assert "3 items" in issue.message and "(2)" in issue.message
    top = rejects(write(tmp_path, "[1, 2, 3]"), Limits(max_array_items=2))
    assert top.pointer == ""


def test_the_limits_reach_component_files(tmp_path):
    component = tmp_path / "c.json"
    component.write_text('{"a": [1, 2, 3]}')
    doc = fleet(0)
    doc["version"] = "1.1"
    doc["components"] = [{"name": "c", "version": "1", "path": "c.json"}]
    path = write(tmp_path, json.dumps(doc), "doc.json")
    with pytest.raises(SchemaValidationError) as caught:
        load_document(path, Limits(max_array_items=2))
    assert "3 items" in caught.value.diagnostics[0].message


# --- KF101 names the file ------------------------------------------------------------


@pytest.mark.parametrize(
    "content",
    [b"", b'{"version": "0.1", "model":', b'{"a": "\xff"}', b"\xef\xbb\xbf{}"],
    ids=["empty", "truncated", "bad-utf8", "bom"],
)
def test_kf101_names_the_file(tmp_path, content):
    path = write(tmp_path, content, "broken-model.json")
    issue = rejects(path)
    assert issue.code == "KF101" and str(path) in issue.message


def test_a_missing_file_is_named(tmp_path):
    missing = tmp_path / "nothing.json"
    issue = rejects(missing)
    assert str(missing) in issue.message


# --- compiling: instance and entity budgets ------------------------------------------


def compile_with(tmp_path, count, limits):
    path = write(tmp_path, json.dumps(fleet(count)))
    return api.compile(api.load(path), limits=limits)


def test_instance_budget(tmp_path):
    assert len(compile_with(tmp_path, 4, Limits(max_instances=4)).instances) == 4
    with pytest.raises(CompileError) as caught:
        compile_with(tmp_path, 5, Limits(max_instances=4))
    (issue,) = caught.value.diagnostics
    assert issue.code == "KF313" and issue.pointer == "/instances"
    assert "5 instances" in issue.message and "(4)" in issue.message


def test_entity_budget(tmp_path):
    ok = compile_with(tmp_path, 4, Limits(max_entities=12))  # 4 x (2 bodies + 1 joint)
    assert len(ok.bodies) + len(ok.joints) == 12
    with pytest.raises(CompileError) as caught:
        compile_with(tmp_path, 4, Limits(max_entities=11))
    (issue,) = caught.value.diagnostics
    assert issue.code == "KF313" and "11 bodies, joints and frames" in issue.message
    assert "instance" in issue.message


def test_the_budget_is_checked_before_anything_is_built(tmp_path, monkeypatch):
    from kinforge.compiler import compiler_v0

    def boom(*args, **kwargs):
        raise AssertionError("an instance was expanded")

    monkeypatch.setattr(compiler_v0, "_instantiate_assembly", boom)
    with pytest.raises(CompileError):
        compile_with(tmp_path, 3, Limits(max_instances=2))


def test_frames_count_toward_the_entity_budget(tmp_path):
    doc = fleet(2)
    doc["model"]["frames"] = [{"name": "tip", "attached_to": "arm"}]
    path = write(tmp_path, json.dumps(doc))
    loaded = api.load(path)
    assert api.compile(loaded, limits=Limits(max_entities=8))  # 2 x 4
    with pytest.raises(CompileError):
        api.compile(loaded, limits=Limits(max_entities=7))


# --- the diagnostic cap --------------------------------------------------------------


def diagnostics(count):
    return tuple(Diagnostic(f"/p/{k:04d}", "KF103", f"fault {k}") for k in range(count))


def test_an_error_keeps_the_cap_and_counts_the_rest():
    full = KinforgeError(diagnostics=diagnostics(DEFAULT_LIMITS.max_diagnostics))
    assert len(full.diagnostics) == DEFAULT_LIMITS.max_diagnostics
    assert all(d.code == "KF103" for d in full.diagnostics)

    over = KinforgeError(diagnostics=diagnostics(DEFAULT_LIMITS.max_diagnostics + 1))
    *kept, last = over.diagnostics
    assert len(kept) == DEFAULT_LIMITS.max_diagnostics
    assert kept[0].pointer == "/p/0000" and kept[-1].pointer == "/p/0099"
    assert (last.code, last.pointer) == ("KF100", "")
    assert "1 more diagnostics omitted" in last.message
    assert len(str(over).splitlines()) == DEFAULT_LIMITS.max_diagnostics + 1


def test_to_json_keeps_its_shape_when_capped():
    shaped = json.loads(KinforgeError(diagnostics=diagnostics(250)).to_json())
    assert len(shaped) == 101
    assert set(shaped[-1]) == set(shaped[0])
    assert "150 more" in shaped[-1]["message"]


# --- through main() and a subprocess: controlled rejection ---------------------------


def many_faults(count):
    return json.dumps({"version": "0.1", "model": {"bodies": [{}] * count}})


CASES = {
    "truncated": ('{"version": "0.1", "model":', "KF101", 1),
    "bad-bytes": (b'{"a": "\xff"}', "KF101", 1),
    "deep": ("[" * 100_000, "KF101", 1),
    "huge-int": ('{"version": "0.1", "mass": ' + "9" * 5000 + "}", "KF101", 1),
    "duplicate": ('{"version": "0.1", "version": "0.1"}', "KF103", 1),
    "many-faults": (many_faults(1000), "KF100", 1),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_main_rejects_without_a_traceback_or_output(tmp_path, capsys, name):
    text, code, status = CASES[name]
    path = write(tmp_path, text)
    out = tmp_path / "out.sdf"
    assert main(["build", str(path), "--out", str(out)]) == status
    err = capsys.readouterr().err
    assert code in err and "Traceback" not in err
    assert len(err.splitlines()) <= DEFAULT_LIMITS.max_diagnostics + 2
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.json"]


@pytest.mark.parametrize("name", ["truncated", "deep", "huge-int", "many-faults"])
def test_a_subprocess_rejects_cleanly(tmp_path, name):
    text, code, _ = CASES[name]
    path = write(tmp_path, text)
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    run = subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", "build", str(path), "--out", "o.sdf"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 1
    assert code in run.stderr and "Traceback" not in run.stderr
    assert str(path) in run.stderr or code == "KF100"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.json"]


def test_main_reports_the_instance_budget(tmp_path, capsys):
    path = write(tmp_path, json.dumps(fleet(DEFAULT_LIMITS.max_instances + 1)))
    out = tmp_path / "out.sdf"
    assert main(["build", str(path), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "KF313" in err and "Traceback" not in err and not out.exists()
