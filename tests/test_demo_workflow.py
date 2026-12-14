"""The scripted offline review workflow and the README quick start that mirrors it."""

import os
import re
import shlex
import stat
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "demo-workflow.sh"
README = ROOT / "README.md"
TIMING = ROOT / "docs" / "quickstart-timing.md"
STEPS = [
    "init",
    "validate",
    "inspect",
    "diff",
    "check",
    "lint",
    "build",
    "the broken variants",
]


def tool_dir(tmp_path: Path, diff_status: int | None = None) -> Path:
    """A PATH entry with `kinforge` and `python` for the interpreter under test."""
    folder = tmp_path / "bin"
    folder.mkdir()
    env = f"env PYTHONPATH={shlex.quote(os.environ.get('PYTHONPATH', ''))} "
    python = shlex.quote(sys.executable)
    body = f'exec {env}{python} -m kinforge.cli "$@"'
    if diff_status is not None:  # pretend `diff` exits with another status
        body = (
            f'{env}{python} -m kinforge.cli "$@"; status=$?\n'
            f'if [ "$1" = diff ]; then exit {diff_status}; fi\nexit $status'
        )
    for name, text in (
        ("kinforge", body),
        ("python", f'exec {python} "$@"'),
    ):
        path = folder / name
        path.write_text(f"#!/bin/sh\n{text}\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return folder


def run_script(tmp_path, **kwargs):
    env = {
        "PATH": f"{tool_dir(tmp_path, **kwargs)}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path),
    }
    return subprocess.run(  # nosec B603 B607
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        env=env,
        cwd=tmp_path,
    )


def test_the_workflow_passes_from_a_clean_directory_with_a_space(tmp_path):
    r = run_script(tmp_path)
    assert r.returncode == 0, r.stderr + r.stdout[-2000:]
    for step in STEPS:
        assert f"== {step}" in r.stdout or step in r.stdout, step
    assert "right/marker in right/base: [0.4, 0.0, 0.0]" in r.stdout
    assert (
        "moved by 0.25 m along x: right/arm_link, right/base, right/marker" in r.stdout
    )
    assert "KF201 /model/joints/0/parent" in r.stdout
    assert "KF201 /model/frames/1/attached_to" in r.stdout
    assert "Offline review workflow passed in" in r.stdout
    # it ran in a directory with a space, and cleaned up after itself
    assert list(tmp_path.glob("tmp*")) == [] or all(
        not p.joinpath("demo workspace").exists() for p in tmp_path.glob("tmp*")
    )


def test_an_unexpected_exit_status_fails_the_workflow(tmp_path):
    r = run_script(tmp_path, diff_status=0)
    assert r.returncode == 1
    assert (
        "FAIL:" in r.stderr
        and "diff" in r.stderr
        and "exited 0, expected 4" in r.stderr
    )


def test_the_script_names_no_repository_path():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "examples/" not in text and "tests/fixtures" not in text
    assert "$root" not in text and "$PWD/" not in text


def quick_start_commands():
    section = README.read_text(encoding="utf-8").split("## Quick start", 1)[1]
    block = re.search(r"```bash\n(.*?)```", section, re.S).group(1)
    commands = []
    for line in block.splitlines():
        text, _, comment = line.partition("#")
        status = re.search(r"exit status (\d+)", comment)
        commands.append((text.strip(), int(status.group(1)) if status else 0))
    return [c for c in commands if c[0]]


def test_the_readme_quick_start_runs_as_written(tmp_path):
    commands = quick_start_commands()
    assert commands[0][0].startswith("pip install kinforge")
    work = tmp_path / "quick start"
    work.mkdir()
    env = {"PATH": f"{tool_dir(tmp_path)}:/usr/bin:/bin", "HOME": str(tmp_path)}
    for command, status in commands[1:]:
        assert command.startswith("kinforge "), command
        r = subprocess.run(  # nosec B603
            shlex.split(command), capture_output=True, text=True, env=env, cwd=work
        )
        assert r.returncode == status, (command, r.returncode, r.stderr[-400:])
    assert sorted(p.name for p in work.iterdir()) == [
        "cell.left_arm.joint_states.json",
        "cell.right.joint_states.json",
        "cell.sdf",
        "demo",
        "right.right.joint_states.json",
        "right.urdf",
    ]


def test_the_readme_quick_start_and_the_script_run_the_same_commands():
    script = SCRIPT.read_text(encoding="utf-8")
    for command, _ in quick_start_commands()[1:]:
        words = command.split()
        assert f"kinforge {words[1]}" in script, command
        for word in words:
            if word.startswith("demo/"):
                assert Path(word).stem in script, command
            if word.startswith("--"):
                assert word in script, command


def test_the_timing_page_separates_the_goal_from_the_measurement():
    if not TIMING.exists():
        pytest.skip("docs are not shipped in the source distribution")
    text = TIMING.read_text(encoding="utf-8")
    assert "**Goal:**" in text and "## Measurement" in text
    for needed in ("Machine", "OS", "Python"):
        assert needed in text
