"""The diff command and report renderers, run as subprocesses."""

import copy
import json
import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

from kinforge.review.diff import Change, DiffResult
from kinforge.review.impact import Cause, Impact, ImpactResult
from kinforge.review.report import render_markdown, render_text

REPO = Path(__file__).resolve().parent.parent
BASE = REPO / "examples/dual_arm.json"
MOVED = REPO / "tests/fixtures/dual_arm_moved.json"
BROKEN = REPO / "tests/fixtures/dual_arm_broken.json"
GOLDEN = REPO / "tests/golden/diff"


def run_cli(*args, env=None):
    base = {
        k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "KINFORGE_DEBUG")
    }
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", *args],
        capture_output=True,
        text=True,
        env={**base, **(env or {})},
    )


def write(tmp_path, name, data):
    path = tmp_path / name
    path.write_text(json.dumps(data))
    return str(path)


def edited(edit):
    data = json.loads(BASE.read_text())
    edit(data)
    return data


# --- exit statuses and content ---------------------------------------------


def test_reordered_equivalent_inputs_exit_zero_with_empty_report(tmp_path):
    def reverse(doc):
        doc["model"]["bodies"].reverse()
        doc["model"]["frames"].reverse()
        doc["instances"].reverse()

    head = write(tmp_path, "head.json", edited(reverse))
    for fmt in ("text", "markdown"):
        r = run_cli("diff", str(BASE), head, "--format", fmt)
        assert (r.returncode, r.stderr) == (0, "")
        assert "No changes." in r.stdout
    data = json.loads(run_cli("diff", str(BASE), head, "--format", "json").stdout)
    assert data["diff"]["changes"] == [] and data["impact"]["impacts"] == []


def test_baseline_against_moved_gives_one_direct_edit_and_no_left_rows():
    r = run_cli("diff", str(BASE), str(MOVED), "--units", "mm")
    assert (r.returncode, r.stderr) == (4, "")
    assert "1 direct change(s), 4 derived (lengths in mm)" in r.stdout
    assert "2000 -> 2250 mm" in r.stdout
    assert "right/marker moved  geometry (250, 0, 0) mm, 0 rad" in r.stdout
    assert "left" not in r.stdout
    assert r.stdout.index("Direct changes:") < r.stdout.index("Derived motion:")


def test_baseline_against_broken_exits_one_labelled_head_and_prints_no_report():
    r = run_cli("diff", str(BASE), str(BROKEN))
    assert r.returncode == 1 and r.stdout == ""
    assert "head: error KF201 /model/frames/1/attached_to" in r.stderr
    r = run_cli("diff", str(BROKEN), str(BASE), "--format", "json")
    assert r.returncode == 1 and r.stdout == ""
    assert "base: error KF201" in r.stderr


def test_joint_bound_change_is_one_direct_edit_and_no_derived_rows(tmp_path):
    def edit(doc):
        doc["model"]["joints"][0]["limits"]["upper"] = 3.1

    head = write(tmp_path, "head.json", edited(edit))
    r = run_cli("diff", str(BASE), head)
    assert r.returncode == 4
    assert "1 direct change(s), 0 derived" in r.stdout
    assert "Derived motion" not in r.stdout
    assert run_cli("diff", str(BASE), head, "--fail-on", "derived").returncode == 0
    assert run_cli("diff", str(BASE), head, "--fail-on", "direct").returncode == 4


def test_fail_on_matrix_for_moved_fixture():
    for mode in ("direct", "derived", "any"):
        assert run_cli("diff", str(BASE), str(MOVED), "--fail-on", mode).returncode == 4


def test_tolerance_flags_hide_small_changes():
    assert run_cli("diff", str(BASE), str(MOVED), "--length-tol", "0.3").returncode == 0
    r = run_cli("diff", str(BASE), str(MOVED), "--length-tol", "0.2")
    assert r.returncode == 4


def test_limit_truncates_text_and_markdown_but_not_json():
    for fmt in ("text", "markdown"):
        r = run_cli("diff", str(BASE), str(MOVED), "--limit", "2", "--format", fmt)
        assert "3 more row(s) omitted" in r.stdout
    r = run_cli("diff", str(BASE), str(MOVED), "--limit", "0")
    assert "5 more row(s) omitted" in r.stdout and "Direct changes" not in r.stdout
    data = json.loads(
        run_cli(
            "diff", str(BASE), str(MOVED), "--limit", "1", "--format", "json"
        ).stdout
    )
    assert len(data["impact"]["impacts"]) == 4


def test_json_keeps_metres_whatever_units_say():
    data = json.loads(
        run_cli(
            "diff", str(BASE), str(MOVED), "--format", "json", "--units", "mm"
        ).stdout
    )
    assert data["format"] == "kinforge.report/1"
    assert data["diff"]["changes"][0]["after"] == 2.25


def test_usage_errors():
    assert run_cli("diff", str(BASE)).returncode == 2
    assert run_cli("diff", str(BASE), str(MOVED), "--fail-on", "bogus").returncode == 2
    assert run_cli("diff", str(BASE), str(MOVED), "--length-tol", "-1").returncode == 2
    assert run_cli("diff", str(BASE), str(MOVED), "--angle-tol", "x").returncode == 2


def test_help_lists_every_option():
    r = run_cli("diff", "--help")
    assert r.returncode == 0
    for text in ("BASE", "HEAD", "--format", "--units", "--length-tol", "--angle-tol",
                 "--fail-on", "--limit"):  # fmt: skip
        assert text in r.stdout


def test_color_only_on_a_terminal_and_never_with_no_color():
    plain = run_cli("diff", str(BASE), str(MOVED))
    assert "\033[" not in plain.stdout
    assert (
        "\033["
        not in run_cli("diff", str(BASE), str(MOVED), env={"NO_COLOR": "1"}).stdout
    )


# --- goldens (committed; never regenerated by tests) -------------------------
# To refresh deliberately, run the commands below and review the diff:
#   kinforge diff examples/dual_arm.json tests/fixtures/dual_arm_moved.json --units mm
#   (same with --format markdown --units mm, and --format json)


@pytest.mark.parametrize(
    "name, args",
    [
        ("dual_arm_vs_moved.txt", ["--units", "mm"]),
        ("dual_arm_vs_moved.md", ["--units", "mm", "--format", "markdown"]),
        ("dual_arm_vs_moved.json", ["--format", "json"]),
    ],
)
def test_baseline_against_moved_matches_golden(name, args):
    r = run_cli("diff", str(BASE), str(MOVED), *args)
    assert r.returncode == 4
    assert r.stdout == (GOLDEN / name).read_text()


# --- renderers ----------------------------------------------------------------


def hostile_results():
    name = "a|b`c*d_e[f]<g>\\h\ni"
    change = Change("body", name, "add", head_pointer="/model/bodies/0")
    moved = Change("frame", name, "change", "pose/xyz/0", 1.0, 2.0, "m", "/p", "/p")
    impact = Impact(name, "body", name, "moved", (f"body/{name}#add",))
    cause = Cause(f"body/{name}#add", "definition", change)
    return DiffResult((change, moved)), ImpactResult(
        (impact,), (cause,), (f"n|{name}",)
    )


def test_markdown_escapes_special_characters_in_cells():
    diff, impact = hostile_results()
    text = render_markdown(diff, impact)
    escaped = "a\\|b\\`c\\*d\\_e\\[f\\]\\<g\\>\\\\h i"
    assert text.count(escaped) >= 4
    for line in text.splitlines():
        if line.startswith("| body") or line.startswith("| frame"):
            cells = line.replace("\\|", "").split("|")
            assert len(cells) == 8  # six columns plus the outer pipes


def test_render_text_marks_ops_and_colors_when_asked():
    diff, impact = hostile_results()
    plain = render_text(diff, impact)
    assert "  + body" in plain and "  ~ frame" in plain
    assert "\033[" not in plain
    colored = render_text(diff, impact, color=True)
    assert "\033[32m+\033[0m" in colored and "\033[33m~\033[0m" in colored


def test_render_text_without_limit_shows_every_row_and_notes():
    diff, impact = hostile_results()
    text = render_text(diff, impact, limit=None)
    assert "omitted" not in text and "note: n|" in text
    assert "no cause" not in text


def test_state_and_added_rows_render(tmp_path):
    def edit(doc):
        doc["instances"][1]["initial_joints"]["shoulder"] = 0.0

    head = write(tmp_path, "head.json", edited(edit))
    out = run_cli("diff", str(BASE), head).stdout
    assert "state (0, 0, 0) m, 1.5708 rad" in out
    renamed = copy.deepcopy(
        edited(lambda d: d["instances"][1].update(name="r2", namespace="r2"))
    )
    out = run_cli("diff", str(BASE), write(tmp_path, "h2.json", renamed)).stdout
    assert "r2/base added  <- instance/r2#add" in out
    assert "right/base removed" in out


# --- in process (also covers the renderers for the coverage report) ------------


@pytest.mark.parametrize("fmt", ["text", "markdown", "json"])
def test_main_returns_four_and_prints_the_report(fmt, capsys):
    from kinforge.cli import main

    assert main(["diff", str(BASE), str(MOVED), "--format", fmt, "--units", "mm"]) == 4
    out, err = capsys.readouterr()
    assert err == "" and "right/marker" in out
    assert out.endswith("\n")


def test_main_returns_zero_for_identical_models(capsys):
    from kinforge.cli import main

    assert main(["diff", str(BASE), str(BASE)]) == 0
    assert "No changes." in capsys.readouterr().out
