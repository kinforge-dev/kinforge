"""scripts/model_review.py against temporary git repositories."""

import importlib.util
import json
import os
import re
import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "model_review"
SCRIPT = ROOT / "scripts" / "model_review.py"
DUAL = json.loads((ROOT / "examples" / "dual_arm.json").read_text())

pytestmark = pytest.mark.skipif(
    shutil.which("git") is None, reason="git is not installed"
)

spec = importlib.util.spec_from_file_location("model_review", SCRIPT)
review = importlib.util.module_from_spec(spec)
sys.modules["model_review"] = review
spec.loader.exec_module(review)


def git(repo, *args):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
    }
    done = subprocess.run(  # nosec B603 B607
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
         "-c", "commit.gpgsign=false", *args],
        cwd=repo, capture_output=True, text=True, env=env, check=True,
    )  # fmt: skip
    return done.stdout.strip()


def commit(repo, files, message="change"):
    """Write (text or dict as JSON) or delete (None) files, then commit."""
    for name, content in files.items():
        path = repo / name
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    commit(root, {"README.md": "docs", "cell/dual_arm.json": DUAL}, "base")
    git(root, "checkout", "-q", "-b", "feature")
    return root


def run(repo, tmp_path, *extra, base="main", head="feature"):
    out = tmp_path / "out"
    status = review.main([base, head, str(out), "--repo", str(repo), *extra])
    summary = (out / "summary.md").read_text() if (out / "summary.md").exists() else ""
    return status, summary, out


def moved(mut):
    data = json.loads(json.dumps(DUAL))
    mut(data)
    return data


def right_moved(data):
    data["instances"][1]["pose"]["xyz"][0] += 0.25


# --- the acceptance cases ------------------------------------------------------------


def test_modified_model_summary_matches_the_fixture(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    status, summary, out = run(repo, tmp_path)
    assert status == 0
    assert summary == (FIXTURES / "modified.md").read_text()
    data = json.loads((out / "review.json").read_text())
    assert data["format"] == "kinforge.model-review/1"
    (item,) = data["files"]
    assert (item["path"], item["status"], item["ok"]) == (
        "cell/dual_arm.json",
        "modified",
        True,
    )
    assert item["report"]["diff"]["changes"][0]["field"] == "pose/xyz/0"
    assert len(data["revisions"]["merge_base"]) == 40


def test_output_is_deterministic(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    first = run(repo, tmp_path / "a")[2]
    second = run(repo, tmp_path / "b")[2]
    for name in ("summary.md", "review.json", "junit.xml"):
        assert (first / name).read_bytes() == (second / name).read_bytes()


def test_documentation_only_change_succeeds_with_no_model_files_changed(repo, tmp_path):
    commit(repo, {"README.md": "more docs", "notes/other.json": {"version": "1.0"}})
    status, summary, out = run(repo, tmp_path)
    assert status == 0
    assert "No model files changed." in summary
    assert json.loads((out / "review.json").read_text())["files"] == []
    assert 'failures="0"' in (out / "junit.xml").read_text()


def test_added_removed_and_renamed_models(repo, tmp_path):
    new = moved(lambda d: d["instances"][1].update(name="r2", namespace="r2"))
    commit(
        repo,
        {
            "cell/dual_arm.json": None,
            "cell/renamed.json": moved(right_moved),
            "cell/new.json": new,
        },
    )
    status, summary, out = run(repo, tmp_path)
    assert status == 0
    files = json.loads((out / "review.json").read_text())["files"]
    assert [(f["path"], f["old_path"], f["status"]) for f in files] == [
        ("cell/new.json", None, "added"),
        ("cell/renamed.json", "cell/dual_arm.json", "renamed"),
    ]
    assert "New model: 2 instance(s), 4 body(ies), 2 joint(s), 4 frame(s)" in summary
    assert "(added, ok)" in summary and "(renamed, ok)" in summary


def test_rename_with_an_edit_compares_old_and_new(repo, tmp_path):
    git(repo, "mv", "cell/dual_arm.json", "cell/workcell.json")
    commit(repo, {"cell/workcell.json": moved(right_moved)})
    status, summary, out = run(repo, tmp_path)
    assert status == 0
    (item,) = json.loads((out / "review.json").read_text())["files"]
    assert (item["status"], item["old_path"]) == ("renamed", "cell/dual_arm.json")
    assert item["report"]["impact"]["impacts"]
    assert "cell/dual\\_arm.json -> cell/workcell.json (renamed, ok)" in summary


def test_a_removed_model_is_reported(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": None})
    status, summary, _ = run(repo, tmp_path)
    assert (
        status == 0
        and "(removed, ok)" in summary
        and "model file was removed" in summary
    )


# --- failures -------------------------------------------------------------------------


def test_an_invalid_head_model_fails_and_names_the_side(repo, tmp_path):
    def break_it(data):
        data["model"]["frames"][1]["attached_to"] = "missing"

    commit(repo, {"cell/dual_arm.json": moved(break_it)})
    status, summary, out = run(repo, tmp_path)
    assert status == 1
    assert "invalid model on the head side" in summary and "KF201" in summary
    assert "(modified, FAILED)" in summary
    assert 'failures="1"' in (out / "junit.xml").read_text()
    data = json.loads((out / "review.json").read_text())
    assert data["files"][0]["ok"] is False and data["files"][0]["report"] is None


def test_a_base_model_that_was_already_invalid_is_reported_as_base(repo, tmp_path):
    git(repo, "checkout", "-q", "main")
    commit(
        repo,
        {
            "cell/dual_arm.json": moved(
                lambda d: d["model"]["frames"][1].update(attached_to="x")
            )
        },
    )
    git(repo, "checkout", "-q", "-b", "fix")
    commit(repo, {"cell/dual_arm.json": DUAL})
    status, summary, _ = run(repo, tmp_path, base="main", head="fix")
    assert status == 1 and "invalid model on the base side" in summary


def test_a_shallow_clone_is_unavailable_never_clean(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    clone = tmp_path / "clone"
    subprocess.run(  # nosec B603 B607
        ["git", "clone", "-q", "--depth", "1", "--branch", "feature",
         f"file://{repo}", str(clone)], check=True, capture_output=True,
    )  # fmt: skip
    out = tmp_path / "out"
    status = review.main(["origin/feature", "HEAD", str(out), "--repo", str(clone)])
    summary = (out / "summary.md").read_text()
    assert status == 1
    assert "Comparison unavailable" in summary and "shallow" in summary
    assert "No model files changed" not in summary
    assert 'failures="1"' in (out / "junit.xml").read_text()
    assert json.loads((out / "review.json").read_text())["unavailable"]


def test_an_unknown_revision_is_unavailable(repo, tmp_path):
    status, summary, _ = run(repo, tmp_path, base="no-such-branch")
    assert status == 1 and "Comparison unavailable" in summary


def test_a_failing_test_that_names_a_changed_model_fails_the_review(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    junit = tmp_path / "tests.xml"
    junit.write_text(
        '<testsuite><testcase classname="tests.test_cell" name="test_marker">'
        '<failure message="expected 2.0 in cell/dual_arm.json">assert</failure>'
        '</testcase><testcase classname="tests.test_other" name="test_ok"/>'
        '<testcase classname="tests.test_other" name="test_unrelated">'
        '<failure message="boom"/></testcase></testsuite>'
    )
    status, summary, out = run(repo, tmp_path, "--tests-junit", str(junit))
    assert status == 1
    assert "failing test: tests.test\\_cell::test\\_marker" in summary
    assert "unrelated" not in summary
    (item,) = json.loads((out / "review.json").read_text())["files"]
    assert (
        item["failing_tests"] == ["tests.test_cell::test_marker"]
        and item["ok"] is False
    )


def test_a_failing_test_that_names_no_changed_model_is_not_this_jobs_business(
    repo, tmp_path
):
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    junit = tmp_path / "tests.xml"
    junit.write_text(
        '<testsuite><testcase classname="a" name="b"><failure message="x"/></testcase></testsuite>'
    )
    assert run(repo, tmp_path, "--tests-junit", str(junit))[0] == 0


# --- hostile names and archive members ---------------------------------------------------


def test_hostile_paths_and_model_names_are_escaped(repo, tmp_path):
    name = "cell/a|<b>`c*d_[e].json"

    def hostile(data):
        data["model"]["bodies"][0]["name"] = "x|<y>"
        data["assemblies"][0]["bodies"][0] = "x|<y>"
        data["assemblies"][0]["root"] = "x|<y>"
        data["model"]["joints"][0]["parent"] = "x|<y>"
        data["model"]["frames"][1]["attached_to"] = "x|<y>"

    commit(repo, {name: moved(hostile)})
    commit(
        repo,
        {name: moved(lambda d: (hostile(d), d["model"]["bodies"][0].update(mass=9.0)))},
    )
    status, summary, _ = run(repo, tmp_path)
    assert status == 0
    escaped = "cell/a\\|\\<b\\>\\`c\\*d\\_\\[e\\].json"
    assert escaped in summary
    for line in summary.splitlines():
        if line.startswith("|"):
            # every pipe that is not escaped is a column separator
            assert line.replace("\\|", "").count("|") in (3, 4, 5, 6, 7), line
    assert "a|<b>" not in summary


def mergebase(repo):
    return git(repo, "merge-base", "main", "feature")


HOSTILE = "x](https://evil.example/phish) <img src=x onerror=alert(1)> *b* |c|"


def test_names_in_invalid_model_messages_are_escaped(repo, tmp_path):
    def twice(data):
        bodies = data["model"]["bodies"]
        bodies.extend([{"name": HOSTILE, "mass": 1.0} for _ in range(2)])

    commit(repo, {"cell/dual_arm.json": moved(twice)})
    status, summary, _ = run(repo, tmp_path)
    assert status == 1 and "Invalid model" in summary
    # nothing can open a link or a tag: every markup character is escaped
    assert "x\\](https://evil.example/phish)" in summary
    for char in ("]", "<", ">", "*", "|"):
        assert not re.search(
            r"(?<!\\)" + re.escape(char), summary.split("Invalid model**")[1]
        )


def test_unavailable_messages_are_escaped(repo, tmp_path):
    hostile_rev = "main](https://evil.example/x)"
    status, summary, _ = run(repo, tmp_path, base=hostile_rev)
    assert status == 1 and "unavailable" in summary.lower()
    assert "](https://evil.example/x)" not in summary.replace("\\](", "")


@pytest.mark.parametrize(
    "text, path, expected",
    [
        ("expected 2.0 in cell/dual_arm.json", "cell/dual_arm.json", True),
        ("see ./cell/dual_arm.json:12", "cell/dual_arm.json", True),
        ("tests/test_x.py::test[cell/dual_arm.json]", "cell/dual_arm.json", True),
        ("fails on tests/data.json", "a.json", False),
        ("fails on tests/a.json", "a.json", False),
        ("fails on a.json.bak", "a.json", False),
        ("fails on a.jsonl", "a.json", False),
        ("fails on xa.json", "a.json", False),
        ("fails on a.json", "a.json", True),
        ("(a.json)", "a.json", True),
    ],
)
def test_failing_tests_match_whole_paths_only(text, path, expected):
    assert review.names_path(text, path) is expected


def test_an_unrelated_failing_test_does_not_fail_a_root_model(repo, tmp_path):
    commit(repo, {"a.json": DUAL})
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "feature")
    git(repo, "checkout", "-q", "-b", "edit")
    commit(repo, {"a.json": moved(right_moved)})
    junit = tmp_path / "tests.xml"
    junit.write_text(
        '<testsuite><testcase classname="t" name="uses tests/data.json">'
        '<failure message="boom"/></testcase></testsuite>'
    )
    status, summary, _ = run(
        repo, tmp_path, "--tests-junit", str(junit), base="main", head="edit"
    )
    assert status == 0 and "failing test" not in summary


def test_an_oversized_directory_is_refused_before_it_is_archived(
    repo, tmp_path, monkeypatch
):
    monkeypatch.setattr(review, "MAX_EXTRACT_BYTES", 4000)
    archived = []
    real = review.git

    def spy(*args, **kwargs):
        archived.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(review, "git", spy)
    commit(
        repo, {"cell/blob.bin": "x" * 5000, "cell/dual_arm.json": moved(right_moved)}
    )
    status, summary, _ = run(repo, tmp_path)
    assert status == 1 and "too large to extract" in summary
    # Only the small base directory was archived; the oversized head was refused
    # from the tree listing, before git archive could load it into memory.
    assert [a[:3] for a in archived if a[0] == "archive"] == [
        ("archive", "--format=tar", mergebase(repo))
    ]


def test_the_file_count_limit_applies_before_archiving(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(review, "MAX_EXTRACT_FILES", 3)
    files = {f"cell/f{i}.txt": "x" for i in range(4)}
    commit(repo, {**files, "cell/dual_arm.json": moved(right_moved)})
    assert "too large to extract" in run(repo, tmp_path)[1]


def test_links_in_an_archive_directory_are_not_extracted(repo, tmp_path):
    (repo / "cell" / "link.json").symlink_to("/etc/hosts")
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    status, summary, out = run(repo, tmp_path)
    assert status == 0 and "Unavailable" not in summary
    files = [f["path"] for f in json.loads((out / "review.json").read_text())["files"]]
    assert files == ["cell/dual_arm.json"]


def test_a_model_in_the_repository_root_is_read_alone(repo, tmp_path):
    commit(repo, {"top.json": DUAL})
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "feature")
    git(repo, "checkout", "-q", "-b", "edit")
    commit(repo, {"top.json": moved(right_moved)})
    status, summary, _ = run(repo, tmp_path, base="main", head="edit")
    assert status == 0 and "top.json (modified, ok)" in summary


# --- the command line ------------------------------------------------------------------------


def test_the_script_runs_as_a_command(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    out = tmp_path / "cli-out"
    done = subprocess.run(  # nosec B603
        [sys.executable, str(SCRIPT), "main", "feature", str(out), "--repo", str(repo)],
        capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(ROOT)},
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in out.iterdir()) == [
        "junit.xml",
        "review.json",
        "summary.md",
    ]


def test_the_summary_is_capped_below_the_step_summary_limit(
    repo, tmp_path, monkeypatch
):
    monkeypatch.setattr(review, "MAX_SUMMARY_BYTES", 600)
    commit(repo, {"cell/dual_arm.json": moved(right_moved)})
    status, summary, _ = run(repo, tmp_path)
    assert status == 0 and "summary truncated" in summary and len(summary) < 800


# --- files that use features the pull request itself adds -----------------------------------

SCHEMA_FILE = "kinforge/parser/models_v1.py"


def with_unknown_field(data):
    data["components"] = [{"name": "x"}]  # a field the base schema does not know


def test_a_file_using_new_schema_features_is_not_reviewed_and_does_not_fail(
    repo, tmp_path
):
    commit(repo, {SCHEMA_FILE: "# the pull request extends the schema\n"})
    commit(repo, {"cell/dual_arm.json": moved(with_unknown_field)})
    status, summary, out = run(repo, tmp_path)
    assert status == 0
    assert "**Not reviewed:** uses features this pull request adds" in summary
    assert "the base branch's Kinforge cannot read it" in summary
    assert "cell/dual\\_arm.json (modified, not reviewed)" in summary
    assert "1 model file(s) changed, 0 failing, 1 not reviewed." in summary
    (item,) = json.loads((out / "review.json").read_text())["files"]
    assert item["ok"] is True and item["reviewed"] is False
    junit = (out / "junit.xml").read_text()
    assert "<skipped" in junit and "<failure" not in junit and 'skipped="1"' in junit


def test_the_same_file_without_a_schema_change_still_fails(repo, tmp_path):
    commit(repo, {"cell/dual_arm.json": moved(with_unknown_field)})
    status, summary, _ = run(repo, tmp_path)
    assert status == 1
    assert "**Invalid model**" in summary and "Not reviewed" not in summary


def test_a_real_error_fails_even_when_the_schema_changed(repo, tmp_path):
    def duplicate(data):
        data["model"]["bodies"].append(dict(data["model"]["bodies"][0]))

    commit(repo, {SCHEMA_FILE: "# schema\n", "cell/dual_arm.json": moved(duplicate)})
    status, summary, _ = run(repo, tmp_path)
    assert status == 1 and "**Invalid model**" in summary


def test_a_new_feature_mixed_with_a_real_error_fails(repo, tmp_path):
    def both(data):
        with_unknown_field(data)
        data["model"]["bodies"][0]["mass"] = -1.0  # reported in the same pass

    commit(repo, {SCHEMA_FILE: "# schema\n", "cell/dual_arm.json": moved(both)})
    status, summary, _ = run(repo, tmp_path)
    assert status == 1 and "Not reviewed" not in summary


def test_an_added_file_and_an_unknown_version_are_not_reviewed(repo, tmp_path):
    def newer_version(data):
        data["version"] = "9.9"

    commit(
        repo,
        {
            SCHEMA_FILE: "# schema\n",
            "cell/new.json": moved(with_unknown_field),
            "cell/future.json": moved(newer_version),
        },
    )
    status, summary, _ = run(repo, tmp_path)
    assert status == 0
    assert summary.count("**Not reviewed:**") == 2
    assert "cell/new.json (added, not reviewed)" in summary
    assert "cell/future.json (added, not reviewed)" in summary


def test_a_schema_change_with_a_failing_test_naming_the_file_still_fails(
    repo, tmp_path
):
    commit(repo, {SCHEMA_FILE: "# schema\n"})
    commit(repo, {"cell/dual_arm.json": moved(with_unknown_field)})
    junit = tmp_path / "tests.xml"
    junit.write_text(
        '<testsuite><testcase classname="t" name="b">'
        '<failure message="expected 2.0 in cell/dual_arm.json"/></testcase></testsuite>'
    )
    status, summary, _ = run(repo, tmp_path, "--tests-junit", str(junit))
    assert status == 1 and "failing test" in summary


def test_the_not_reviewed_message_is_escaped(repo, tmp_path):
    hostile = "x](https://evil.example/phish) <img src=x> *b*"

    def odd_field(data):
        data[hostile] = 1

    commit(repo, {SCHEMA_FILE: "# schema\n", "cell/dual_arm.json": moved(odd_field)})
    status, summary, _ = run(repo, tmp_path)
    assert status == 0 and "Not reviewed" in summary
    body = summary.split("Not reviewed:**")[1]
    for char in ("<", ">", "]", "*"):
        assert not re.search(r"(?<!\\)" + re.escape(char), body.split("\n")[0])


@pytest.mark.parametrize(
    "diagnostics, expected",
    [
        ((("KF103", "Extra inputs are not permitted"),), True),
        ((("KF103", "Input should be 'box', 'sphere' or 'mesh'"),), True),
        ((("KF102", "Unsupported version '9.9'"),), True),
        ((("KF103", "Extra inputs are not permitted"), ("KF205", "Duplicate")), False),
        ((("KF201", "Unknown body"),), False),
        ((("KF103", "Input should be greater than 0"),), False),
        ((), False),
    ],
)
def test_only_unknown_fields_values_and_versions_look_like_a_newer_schema(
    diagnostics, expected
):
    from kinforge.errors import Diagnostic, KinforgeError

    exc = KinforgeError(
        diagnostics=tuple(
            Diagnostic("/x", code, message) for code, message in diagnostics
        )
    )
    assert review.looks_like_a_newer_schema(exc) is expected


def test_adds_schema_features_looks_at_old_and_new_paths():
    change = review.FileChange
    assert review.adds_schema_features(
        [change("modified", "kinforge/schema/v1.2.json")]
    )
    assert review.adds_schema_features(
        [change("renamed", "x/y.py", "kinforge/parser/a.py")]
    )
    assert not review.adds_schema_features(
        [change("modified", "kinforge/exporters/sdf.py")]
    )
    assert not review.adds_schema_features([])
