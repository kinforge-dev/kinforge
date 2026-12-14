"""The palletizing demo script, run end to end against the repository's cell."""

import os
import shlex
import stat
import subprocess  # nosec B404
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "palletizing-demo.sh"


def tool_dir(tmp_path: Path, broken: str | None = None) -> Path:
    """A PATH entry with `kinforge` and `python` for the interpreter under test.

    ``broken`` names a subcommand whose exit status is forced to 0, to prove the
    script checks exit statuses and does not only print them.
    """
    folder = tmp_path / "bin"
    folder.mkdir()
    env = f"env PYTHONPATH={shlex.quote(os.environ.get('PYTHONPATH', ''))} "
    python = shlex.quote(sys.executable)
    body = f'exec {env}{python} -m kinforge.cli "$@"'
    if broken:
        body = (
            f'{env}{python} -m kinforge.cli "$@"; status=$?\n'
            f'if [ "$1" = {broken} ]; then exit 0; fi\nexit $status'
        )
    for name, text in (
        ("kinforge", body),
        ("python", f'exec {env}{python} "$@"'),
    ):
        path = folder / name
        path.write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return folder


def run(tmp_path, **kwargs):
    env = {
        "PATH": f"{tool_dir(tmp_path, **kwargs)}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
    }
    return subprocess.run(  # nosec B603 B607
        ["bash", str(SCRIPT)], capture_output=True, text=True, env=env, cwd=tmp_path
    )


def test_the_demo_passes_in_a_directory_with_a_space(tmp_path):
    result = run(tmp_path)
    assert result.returncode == 0, result.stderr + result.stdout[-2000:]
    out = result.stdout
    assert "PASS — 5 tests, 5 passed" in out
    assert "FAIL — 5 tests, 4 passed, 1 failed" in out
    assert "arm_b/pedestal and outfeed/frame are 0.1500 m apart" in out
    assert "placements /instances/6 and /instances/3" in out
    assert (
        "smallest repair: move outfeed/frame by (0.0, 0.05, 0.0) m (edit /instances/3)"
        in out
    )
    assert "attach/mate/xyz/1: 0 -> -120 mm" in out
    assert "attach/mate/xyz/1: -120 -> -65 mm" in out
    assert "### cell/cell.json (modified, ok)" in out
    assert "the summaries name the outfeed and /instances/3/attach/mate/xyz/1" in out
    assert "palletizing demo passed" in out
    assert not list(tmp_path.glob("tmp*/cell workspace"))  # cleaned up


def test_a_wrong_exit_status_fails_the_demo(tmp_path):
    result = run(tmp_path, broken="test")
    assert result.returncode == 1
    assert "FAIL:" in result.stderr and "exited 0, expected 5" in result.stderr


def test_the_script_runs_from_a_copy_not_from_the_repository_files():
    text = SCRIPT.read_text(encoding="utf-8")
    assert 'cp -R "$source_dir"/. "$work"' in text and 'cd "$work"' in text
