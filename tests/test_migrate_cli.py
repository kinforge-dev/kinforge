"""Exercise the migration command in fresh Python processes."""

import json
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/simple_arm.json"
REPORT = [{"pointer": "/version", "before": "0.1", "after": "1.0"}]


def _run(
    source: Path, *args: str, inject_replace_failure: bool = False
) -> subprocess.CompletedProcess[str]:
    if inject_replace_failure:
        command = [
            "-c",
            """
from kinforge.cli import main
from kinforge.exporters import artifacts
import sys

def fail_replace(source, destination):
    raise OSError("injected publish failure")

artifacts.os.replace = fail_replace
raise SystemExit(main(sys.argv[1:]))
""",
        ]
    else:
        command = ["-m", "kinforge.cli"]
    return subprocess.run(  # nosec B603
        [sys.executable, *command, "migrate", str(source), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


@pytest.fixture
def source(tmp_path: Path) -> Path:
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    version = raw.pop("version")
    path = tmp_path / "source.json"
    # Put the version at the end and use compact formatting to test key order.
    path.write_text(json.dumps({**raw, "version": version}), encoding="utf-8")
    return path


def _expected(source: Path) -> str:
    """The input text with only the version value rewritten."""
    text = source.read_text(encoding="utf-8")
    assert text.count('"version": "0.1"') == 1
    return text.replace('"version": "0.1"', '"version": "1.0"')


@pytest.mark.parametrize("fmt", ["text", "json"])
def test_stdout_preview_and_stderr_report(source: Path, fmt: str) -> None:
    original = source.read_bytes()
    result = _run(source, "--to", "1.0", "--format", fmt)
    assert result.returncode == 0
    assert result.stdout == _expected(source)
    assert source.read_bytes() == original
    if fmt == "json":
        assert json.loads(result.stderr) == REPORT
    else:
        assert "/version" in result.stderr
        assert "0.1" in result.stderr
        assert "1.0" in result.stderr


@pytest.mark.parametrize("write_mode", [(), ("--in-place",), ("--out", "output.json")])
def test_check_skips_all_writes(source: Path, write_mode: tuple[str, ...]) -> None:
    original = source.read_bytes()
    destination = source.with_name("output.json")
    args = ("--out", str(destination)) if write_mode[:1] == ("--out",) else write_mode
    result = _run(source, "--check", "--format", "json", *args)
    assert result.returncode == 1
    assert result.stdout == ""
    assert json.loads(result.stderr) == REPORT
    assert source.read_bytes() == original
    assert not destination.exists()


@pytest.mark.parametrize("in_place", [False, True])
def test_write_mode(source: Path, in_place: bool) -> None:
    original = source.read_bytes()
    expected = _expected(source).encode("utf-8")
    destination = source if in_place else source.with_name("output.json")
    args = ("--in-place",) if in_place else ("--out", str(destination))
    result = _run(source, *args, "--format", "json")
    assert result.returncode == 0
    assert result.stdout == ""
    assert json.loads(result.stderr) == REPORT
    assert destination.read_bytes() == expected
    assert source.read_bytes() == (expected if in_place else original)


@pytest.mark.parametrize("alias", ["same", "hardlink", "symlink"])
def test_out_refuses_to_overwrite_the_input(source: Path, alias: str) -> None:
    destination = source
    if alias == "hardlink":
        destination = source.with_name("alias.json")
        destination.hardlink_to(source)
    elif alias == "symlink":
        destination = source.with_name("alias.json")
        destination.symlink_to(source)
    original = source.read_bytes()
    result = _run(source, "--out", str(destination), "--format", "json")
    assert result.returncode == 1
    assert result.stdout == ""
    message = json.loads(result.stderr)[0]["message"]
    assert ("symlink" if alias == "symlink" else "overwrite input") in message
    assert source.read_bytes() == destination.read_bytes() == original


@pytest.mark.parametrize("in_place", [False, True])
def test_publish_failure_leaves_files_untouched(source: Path, in_place: bool) -> None:
    original = source.read_bytes()
    destination = source.with_name("output.json")
    destination.write_bytes(b"existing destination")
    args = ("--in-place",) if in_place else ("--out", str(destination))
    result = _run(source, *args, inject_replace_failure=True)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "injected publish failure" in result.stderr
    assert source.read_bytes() == original
    assert destination.read_bytes() == b"existing destination"
    assert not list(source.parent.glob(".kinforge-*"))


def test_invalid_source_retains_original_diagnostic_and_destination(
    source: Path,
) -> None:
    raw = json.loads(source.read_text(encoding="utf-8"))
    raw["model"]["joints"][0]["parent"] = "missing"
    source.write_text(json.dumps(raw), encoding="utf-8")
    original = source.read_bytes()
    destination = source.with_name("output.json")
    destination.write_bytes(b"existing destination")
    result = _run(source, "--out", str(destination), "--format", "json")
    assert result.returncode == 1
    assert result.stdout == ""
    (diagnostic,) = json.loads(result.stderr)
    assert (diagnostic["code"], diagnostic["pointer"]) == (
        "KF201",
        "/model/joints/0/parent",
    )
    assert source.read_bytes() == original
    assert destination.read_bytes() == b"existing destination"


def test_unsupported_target_preserves_the_library_error(source: Path) -> None:
    result = _run(source, "--to", "0.1", "--format", "json")
    assert result.returncode == 1
    assert result.stdout == ""
    assert json.loads(result.stderr)[0]["code"] == "KF105"


def test_conflicting_write_modes_are_a_usage_error(source: Path) -> None:
    result = _run(source, "--out", str(source.with_name("output.json")), "--in-place")
    assert result.returncode == 2
    assert result.stdout == ""
    assert "--in-place" in result.stderr
    assert "--out" in result.stderr


def test_migrated_text_keeps_everything_but_the_version(tmp_path: Path) -> None:
    """Key order, indentation, line endings and number spelling stay as written."""
    text = (
        '{\r\n  "model": {"bodies": [{"name": "b", "mass": 1.50,\r\n'
        '    "visual": {"type": "box", "size": [1e0, 0.10, 2.0E-1]}}]},\r\n'
        '  "assemblies": [{"name": "a", "root": "b", "bodies": ["b"]}],\r\n'
        '  "instances": [{"name": "i", "assembly": "a"}],\r\n'
        '  "version"   :   "0.1"\r\n}\r\n'
    )
    path = tmp_path / "odd.json"
    path.write_bytes(text.encode("utf-8"))
    result = _run(path)
    assert result.returncode == 0, result.stderr
    assert result.stdout == text.replace('"0.1"', '"1.0"').replace("\r\n", "\n")  # pipe
    assert (
        "1.50" in result.stdout and "1e0" in result.stdout and "2.0E-1" in result.stdout
    )
    out = tmp_path / "out.json"
    assert _run(path, "--out", str(out)).returncode == 0
    assert out.read_bytes() == text.replace('"0.1"', '"1.0"').encode()
    assert path.read_bytes() == text.encode()


def test_only_the_top_level_version_is_rewritten(tmp_path: Path) -> None:
    from kinforge.migrate import patch_version

    text = '{"a": {"version": "0.1"}, "version": "0.1", "b": ["version"]}'
    assert (
        patch_version(text, "1.0")
        == '{"a": {"version": "0.1"}, "version": "1.0", "b": ["version"]}'
    )
    assert patch_version('{"version": 1}', "1.0") is None  # not a string
    assert patch_version('{"a": 1}', "1.0") is None  # no version
    assert patch_version("[1]", "1.0") is None  # not an object
    assert patch_version('{"a": ', "1.0") is None  # cut off


# --- up to date: a no-op that says so; an explicit same-version request: refused ----


def _current(source: Path, version: str) -> bytes:
    """Rewrite the fixture at ``version`` (1.0 or 1.1) and return its bytes."""
    raw = json.loads(source.read_text(encoding="utf-8"))
    raw["version"] = version
    data = json.dumps(raw).encode("utf-8")
    source.write_bytes(data)
    return data


@pytest.mark.parametrize("version", ["1.0", "1.1"])
@pytest.mark.parametrize("mode", [("--check",), (), ("--in-place",)])
def test_a_file_that_is_already_current_is_left_alone_and_exits_0(
    source: Path, version: str, mode: tuple[str, ...]
) -> None:
    """Projects run ``--check`` in CI to confirm their files are current."""
    original = _current(source, version)
    result = _run(source, *mode)
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert (
        f"Nothing to migrate: {source} is already at schema version {version}."
        in result.stderr
    )
    assert source.read_bytes() == original


def test_nothing_to_migrate_in_json_is_an_empty_report_and_writes_no_output(
    source: Path,
) -> None:
    original = _current(source, "1.1")
    destination = source.with_name("output.json")
    result = _run(source, "--out", str(destination), "--format", "json")
    assert result.returncode == 0 and result.stdout == ""
    assert json.loads(result.stderr) == []
    assert not destination.exists()
    assert source.read_bytes() == original


def test_a_current_file_that_does_not_compile_is_still_reported(source: Path) -> None:
    raw = json.loads(source.read_text(encoding="utf-8"))
    raw["version"] = "1.0"
    raw["model"]["joints"][0]["parent"] = "missing"
    source.write_text(json.dumps(raw), encoding="utf-8")
    result = _run(source, "--check", "--format", "json")
    assert result.returncode == 1
    assert json.loads(result.stderr)[0]["code"] == "KF201"


@pytest.mark.parametrize("mode", [(), ("--in-place",), ("--check",)])
def test_naming_the_version_the_file_already_has_is_refused(
    source: Path, mode: tuple[str, ...]
) -> None:
    original = _current(source, "1.0")
    result = _run(source, "--to", "1.0", *mode)
    assert result.returncode == 1
    assert result.stdout == ""
    assert "KF116" in result.stderr
    assert "already at schema version '1.0'" in result.stderr
    assert "nothing to migrate" in result.stderr
    assert source.read_bytes() == original


def test_an_older_file_still_needs_migration_by_default_and_check_says_so(
    source: Path,
) -> None:
    original = source.read_bytes()  # version 0.1
    result = _run(source, "--check")
    assert result.returncode == 1
    assert "'0.1'" in result.stderr and "'1.0'" in result.stderr
    assert source.read_bytes() == original
