"""`kinforge test`: results, JUnit and JSON reports, selection and exit statuses."""

import json
import os
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest
from defusedxml.ElementTree import fromstring
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parent.parent
SUITES = ROOT / "tests/fixtures/model_tests"
PASSING = SUITES / "dual_arm.tests.json"
FAILING = SUITES / "moved_fails.tests.json"
MALFORMED = SUITES / "malformed.tests.json"
SCHEMA = json.loads(
    (ROOT / "kinforge/schema/test-report-v1.json").read_text(encoding="utf-8")
)
UNITS = {"length": "m", "angle": "rad", "mass": "kg"}


def kinforge(*args, cwd=None):
    return subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", "test", *map(str, args)],
        capture_output=True,
        text=True,
        cwd=cwd,
    )


def checked(text: str) -> dict:
    data = json.loads(text)
    Draft202012Validator(SCHEMA).validate(data)
    return data


def test_all_passing_exits_zero_with_only_the_report_on_stdout():
    r = kinforge(PASSING)
    assert (r.returncode, r.stderr) == (0, "")
    assert r.stdout == "PASS — 2 tests, 2 passed, 0 failed, 0 errors, 0 skipped\n"


def test_two_passes_and_one_failure_agree_in_every_format(tmp_path):
    junit, report = tmp_path / "r.xml", tmp_path / "r.json"
    r = kinforge(PASSING, FAILING, "--junit", junit, "--json", report)
    assert r.returncode == 5 and r.stderr == ""
    assert "FAIL — 3 tests, 2 passed, 1 failed, 0 errors, 0 skipped" in r.stdout
    data = checked(report.read_text(encoding="utf-8"))
    assert data["status"] == "fail"
    assert data["counts"] == {
        "tests": 3,
        "passed": 2,
        "failures": 1,
        "errors": 0,
        "skipped": 0,
    }
    root = fromstring(report_bytes := junit.read_bytes())
    assert report_bytes.startswith(b"<?xml")
    assert dict(root.attrib) == {
        "tests": "3",
        "failures": "1",
        "errors": "0",
        "skipped": "0",
    }
    assert len(root.findall("./testsuite/testcase")) == 3
    (failure,) = root.findall(".//failure")
    for detail in ("expected", "measured", "tolerance", "owners right", "basis world"):
        assert detail in failure.get("message")
    # stdout in JSON mode is the same report as the file
    again = kinforge(PASSING, FAILING, "--format", "json")
    assert again.returncode == 5
    assert checked(again.stdout) == data


def test_names_with_markup_characters_survive_every_format(tmp_path):
    junit = tmp_path / "r.xml"
    kinforge(FAILING, "--junit", junit)
    (case,) = fromstring(junit.read_bytes()).findall(".//testcase")
    assert case.get("name") == 'Right marker stayed put <&"quoted">'
    raw = junit.read_text(encoding="utf-8")
    assert "&lt;&amp;" in raw and "<&" not in raw.split("<testcase", 1)[1].split(">")[0]
    data = checked(kinforge(FAILING, "--format", "json").stdout)
    assert data["suites"][0]["cases"][0]["outcome"]["name"].endswith('<&"quoted">')


def test_malformed_suite_is_an_input_error_with_a_pointer(tmp_path):
    junit = tmp_path / "r.xml"
    r = kinforge(MALFORMED, "--junit", junit)
    assert r.returncode == 1
    assert "KF103 /tests/0/expected: Field required" in r.stdout
    assert "ERROR — 1 tests" in r.stdout
    (error,) = fromstring(junit.read_bytes()).findall(".//error")
    assert "/tests/0/expected" in error.get("message")
    # the other suites still run, and the input error wins the exit status
    mixed = kinforge(PASSING, MALFORMED, FAILING)
    assert mixed.returncode == 1 and "FAIL" in mixed.stdout


def test_a_model_that_does_not_compile_is_reported_per_suite(tmp_path):
    suite = tmp_path / "broken.tests.json"
    data = json.loads(PASSING.read_text(encoding="utf-8"))
    data["model"] = os.path.relpath(
        ROOT / "tests/fixtures/dual_arm_broken.json", tmp_path
    )
    suite.write_text(json.dumps(data), encoding="utf-8")
    r = kinforge(suite, PASSING)
    assert r.returncode == 1
    assert "KF201 /model/frames/1/attached_to" in r.stdout
    assert "2 passed" in r.stdout  # the healthy suite still ran


def test_empty_selection_is_a_distinct_status_and_never_a_clean_pass():
    r = kinforge(PASSING, "-k", "no such test")
    assert (r.returncode, r.stdout) == (6, "ERROR — 0 tests collected\n")
    allowed = kinforge(PASSING, "-k", "no such test", "--allow-empty")
    assert (allowed.returncode, allowed.stdout) == (0, "PASS — 0 tests collected\n")
    data = checked(kinforge(PASSING, "-k", "nope", "--format", "json").stdout)
    assert (data["status"], data["counts"]["tests"]) == ("error", 0)
    assert data["allow_empty"] is False


@pytest.mark.parametrize(
    "pattern,count", [("left", 1), ("MARKER", 2), ("*in world", 2), ("Right*", 1)]
)
def test_k_selects_by_name_substring_or_glob_case_insensitively(pattern, count):
    r = kinforge(PASSING, "-k", pattern, "--format", "json")
    assert r.returncode == 0
    assert checked(r.stdout)["counts"]["tests"] == count


def test_order_and_bytes_do_not_depend_on_the_argument_order(tmp_path):
    forward = kinforge(PASSING, FAILING, "--format", "json").stdout
    backward = kinforge(FAILING, PASSING, "--format", "json").stdout
    assert forward == backward
    paths = [s["path"] for s in json.loads(forward)["suites"]]
    assert paths == sorted(paths)
    names = [c["outcome"]["name"] for c in json.loads(forward)["suites"][0]["cases"]]
    assert names == sorted(names)


def test_a_directory_collects_its_tests_json_files(tmp_path):
    folder = tmp_path / "suites"
    folder.mkdir()
    data = json.loads(PASSING.read_text(encoding="utf-8"))
    data["model"] = os.path.relpath(ROOT / "examples/dual_arm.json", folder)
    (folder / "a.tests.json").write_text(json.dumps(data), encoding="utf-8")
    (folder / "ignored.json").write_text("{", encoding="utf-8")
    r = kinforge(folder, "--format", "json")
    assert r.returncode == 0
    assert [s["path"] for s in json.loads(r.stdout)["suites"]] == [
        (folder / "a.tests.json").as_posix()
    ]


@pytest.mark.parametrize("allow", [False, True])
def test_unknown_outcomes_fail_unless_allowed(tmp_path, allow):
    model = json.loads((ROOT / "examples/dual_arm.json").read_text(encoding="utf-8"))
    del model["model"]["bodies"][0]["mass"]
    (tmp_path / "m.json").write_text(json.dumps(model), encoding="utf-8")
    suite = {
        "version": "1.0",
        "model": "m.json",
        "units": UNITS,
        "tests": [
            {
                "name": "mass",
                "assertion": "mass_total",
                "subject": {"instances": ["left_arm"]},
                "expected": {"lower": 7, "upper": 7},
            }
        ],
    }
    path = tmp_path / "mass.tests.json"
    path.write_text(json.dumps(suite), encoding="utf-8")
    junit = tmp_path / "r.xml"
    r = kinforge(path, "--junit", junit, *(["--allow-unknown"] if allow else []))
    assert r.returncode == (0 if allow else 5)
    root = fromstring(junit.read_bytes())
    assert (root.find(".//skipped") is not None) == allow
    assert (root.find(".//failure") is not None) == (not allow)
    assert "missing mass for left/base" in r.stdout or allow


def test_reports_are_written_even_when_assertions_fail_and_nothing_else_is(tmp_path):
    out = tmp_path / "reports"
    out.mkdir()
    r = kinforge(FAILING, "--junit", out / "j.xml", "--json", out / "j.json")
    assert r.returncode == 5
    assert sorted(p.name for p in out.iterdir()) == ["j.json", "j.xml"]


def test_an_unwritable_report_path_is_an_error_not_a_traceback(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    r = kinforge(PASSING, "--junit", blocker / "r.xml")  # the parent is a file
    assert r.returncode == 1 and "Traceback" not in r.stderr


def test_report_directories_are_created(tmp_path):
    out = tmp_path / "new" / "dir" / "r.xml"
    assert kinforge(PASSING, "--junit", out).returncode == 0
    assert out.is_file()


def test_usage_errors():
    assert kinforge().returncode == 2
    assert kinforge(PASSING, "--format", "xml").returncode == 2
    missing = kinforge("/nonexistent.tests.json")
    assert missing.returncode == 1 and "KF101" in missing.stdout


def test_help_lists_every_option():
    r = subprocess.run(  # nosec B603
        [sys.executable, "-m", "kinforge.cli", "test", "--help"],
        capture_output=True,
        text=True,
    )
    for option in (
        "-k",
        "--format",
        "--junit",
        "--json",
        "--allow-unknown",
        "--allow-empty",
    ):
        assert option in r.stdout


def test_run_does_not_touch_the_suite_or_model_files(tmp_path):
    work = tmp_path / "work"
    shutil.copytree(ROOT / "tests/fixtures", work / "tests/fixtures")
    shutil.copytree(ROOT / "examples", work / "examples")
    before = {p: p.read_bytes() for p in work.rglob("*") if p.is_file()}
    kinforge(work / "tests/fixtures/model_tests/dual_arm.tests.json")
    assert {p: p.read_bytes() for p in work.rglob("*") if p.is_file()} == before


# --- in process (these also feed the coverage report) ---------------------------


def run_main(capsys, *args):
    from kinforge.cli import main

    status = main(["test", *map(str, args)])
    return status, capsys.readouterr().out


def test_main_statuses_in_process(capsys, tmp_path):
    assert run_main(capsys, PASSING)[0] == 0
    status, out = run_main(capsys, PASSING, FAILING)
    assert status == 5 and "FAIL" in out
    assert run_main(capsys, MALFORMED)[0] == 1
    assert run_main(capsys, PASSING, "-k", "zzz")[0] == 6
    assert run_main(capsys, PASSING, "-k", "zzz", "--allow-empty")[0] == 0


def test_runner_helpers():
    from kinforge.assertions.runner import collect, matches

    assert matches("Right marker", None) and matches("Right marker", "MARK")
    assert not matches("Right marker", "left") and matches("Right marker", "r*r")
    assert collect([PASSING, PASSING]) == [PASSING]
    assert collect([SUITES]) == sorted(SUITES.rglob("*.tests.json"), key=Path.as_posix)
