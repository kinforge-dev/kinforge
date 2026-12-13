"""The inspect command against the dual-arm workcell, in process and as a subprocess."""

import json
import os
import re
import subprocess  # nosec B404
import sys
from math import pi
from pathlib import Path

import pytest

from kinforge.cli import main
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.parser.loader import load_document
from kinforge.review.query import inspect_model

REPO = Path(__file__).resolve().parent.parent
BASELINE = REPO / "examples/dual_arm.json"
MOVED = REPO / "tests/fixtures/dual_arm_moved.json"
README = REPO / "examples/README.md"


def run_cli(*args):
    env = {**os.environ}
    env.pop("KINFORGE_DEBUG", None)
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", *args],
        capture_output=True,
        text=True,
        env=env,
    )


def readme_rows():
    rows = []
    for line in README.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and re.match(r"^(left|right)/", cells[0]):
            base, moved = (
                tuple(float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", cells[i]))
                for i in (2, 3)
            )
            yaw = pi / 2 if "π/2" in cells[4] else 0.0
            rows.append((cells[0], cells[1], base, moved, yaw))
    return rows


def test_readme_table_was_parsed():
    assert len(readme_rows()) == 5


@pytest.mark.parametrize("target,reference,base,moved,yaw", readme_rows())
@pytest.mark.parametrize("path,column", [(BASELINE, 0), (MOVED, 1)])
def test_subprocess_matches_readme_table(
    path, column, target, reference, base, moved, yaw
):
    args = ["inspect", str(path), "--frame", target, "--format", "json"]
    if reference != "world":
        args += ["--relative-to", reference]
    r = run_cli(*args)
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""
    report = json.loads(r.stdout)
    rows = report["frames"] + report["bodies"]
    assert len(rows) == 1
    pose = rows[0]["pose"]
    assert pose["translation"] == pytest.approx((base, moved)[column], abs=1e-9)
    assert pose["rpy"][2] == pytest.approx(yaw, abs=1e-9)


def test_ambiguous_tool0_fails_with_both_candidates():
    r = run_cli("inspect", str(BASELINE), "--frame", "tool0")
    assert r.returncode == 1
    assert r.stdout == ""
    assert "KF207" in r.stderr
    assert "left/tool0" in r.stderr and "right/tool0" in r.stderr
    assert "Traceback" not in r.stderr


def test_ambiguity_related_holds_source_pointers():
    model = compile_v1(load_document(BASELINE))
    from kinforge.errors import KinforgeError
    from kinforge.review.query import resolve_name

    with pytest.raises(KinforgeError) as caught:
        resolve_name(model, "tool0", "frame")
    (issue,) = caught.value.diagnostics
    # Both instances come from one template frame, so the pointers coincide.
    assert issue.related == ("/model/frames/0",)
    assert "left/tool0, right/tool0" in issue.message


def test_local_names_resolve_for_set_and_relative_to():
    r = run_cli(
        "inspect", str(BASELINE), "--frame", "right/marker",
        "--relative-to", "right/base", "--set", "right/shoulder=0.1",
        "--format", "json",
    )  # fmt: skip
    assert r.returncode == 0, r.stderr
    data = json.loads(r.stdout)
    joint = next(j for j in data["joints"] if j["name"] == "right/shoulder")
    assert (joint["position"], joint["source"]) == (0.1, "override")


def test_unknown_name_and_bad_value_are_invalid_input_not_internal():
    r = run_cli("inspect", str(BASELINE), "--frame", "nope")
    assert (r.returncode, r.stdout) == (1, "")
    assert "KF208" in r.stderr
    r = run_cli("inspect", str(BASELINE), "--set", "right/shoulder=99")
    assert r.returncode == 1 and "KF208" in r.stderr and "internal" not in r.stderr


def test_usage_errors():
    assert run_cli("inspect", str(BASELINE), "--set", "oops").returncode == 2
    assert run_cli("inspect", str(BASELINE), "--set", "a=b").returncode == 2
    assert run_cli("inspect", str(BASELINE), "--state", "bogus").returncode == 2
    assert run_cli("inspect").returncode == 2


def test_missing_file_is_diagnostic():
    r = run_cli("inspect", "/nonexistent.json", "--format", "json")
    assert (r.returncode, r.stdout) == (1, "")
    assert "KF101" in r.stderr


def test_json_is_byte_stable_and_pure_stdout():
    a = run_cli("inspect", str(BASELINE), "--format", "json")
    b = run_cli("inspect", str(BASELINE), "--format", "json")
    assert a.returncode == 0 and a.stderr == ""
    assert a.stdout == b.stdout
    assert json.loads(a.stdout)["units"] == {"angle": "rad", "length": "m"}


def test_state_zero_differs_from_default():
    default = json.loads(run_cli("inspect", str(BASELINE), "--format", "json").stdout)
    zero = json.loads(
        run_cli("inspect", str(BASELINE), "--state", "zero", "--format", "json").stdout
    )
    assert default["mode"] == "default" and zero["mode"] == "zero"
    assert {j["source"] for j in zero["joints"] if j["type"] != "fixed"} == {"zero"}
    assert default != zero


def test_text_output(capsys):
    assert main(["inspect", str(BASELINE)]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    assert "2 instances, 4 bodies, 2 joints, 4 frames" in out
    assert "left/marker: owner=left_arm" in out
    assert "xyz=(0.4, 0, 0)" in out
    assert "-0 " not in out


def test_text_output_filtered_and_relative(capsys):
    args = ["inspect", str(MOVED), "--frame", "right/marker"]
    assert main([*args, "--relative-to", "right/base"]) == 0
    out = capsys.readouterr().out
    assert "relative to right/base" in out
    assert "right/marker: owner=right" in out and "left/marker" not in out
    assert "Bodies:" not in out


def test_in_process_does_not_mutate_model():
    model = compile_v1(load_document(BASELINE))
    before = repr(model)
    first = inspect_model(model).to_json()
    assert inspect_model(model).to_json() == first
    assert repr(model) == before


def test_no_files_written(tmp_path):
    r = subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", "inspect", str(BASELINE)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert r.returncode == 0 and list(tmp_path.iterdir()) == []
