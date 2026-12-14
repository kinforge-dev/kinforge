"""Check the Markdown documentation: links, fences, README links and runnable blocks.

Run from anywhere; it checks the repository that contains this script.

* Every relative link and anchor must resolve (``check_links``).
* Every fenced code block must be closed.
* ``README.md`` is the PyPI description, where relative links break, so a link
  to a repository file there must be an absolute ``https://`` URL.
* A fenced block whose info string is ``bash runnable`` is executed in an empty
  temporary directory, one command at a time with line continuations joined.
  ``pip install`` lines are skipped. A command exits 0 unless it ends with a
  comment ``# exit status N``. A failing command is reported as ``file:line``.

``--no-run`` skips the last step, for a machine without ``kinforge`` installed.
"""

import argparse
import os
import re
import subprocess  # nosec B404
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

from check_links import _links, _markdown, _prose, broken_links

FENCE = re.compile(r"^[ \t>]*(`{3,}|~{3,})\s*(.*?)\s*$")
STATUS = re.compile(r"#\s*exit status (\d+)\s*$")
SKIPPED = ("pip install", "python -m pip install", "pip3 install")


def _fences(text: str) -> Iterator[tuple[int, int, str, list[str]]]:
    """Yield (open line, close line or 0, info string, body lines) per fenced block."""
    opener: tuple[int, str, str] | None = None
    body: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if opener is None:
            if match:
                opener = (number, match[1], match[2])
                body = []
            continue
        if match and match[1][0] == opener[1][0] and len(match[1]) >= len(opener[1]):
            if not match[2]:
                yield opener[0], number, opener[2], body
                opener = None
                continue
        body.append(line)
    if opener is not None:
        yield opener[0], 0, opener[2], body


def unclosed_fences(root: Path) -> list[str]:
    """A diagnostic for each fenced block that is never closed."""
    failures = []
    for path in _markdown(root):
        for start, end, _info, _body in _fences(path.read_text(encoding="utf-8")):
            if not end:
                failures.append(
                    f"{path.relative_to(root)}:{start}: fenced block is never closed"
                )
    return failures


def relative_readme_links(root: Path) -> list[str]:
    """README links that PyPI cannot resolve: anything but a URL or an anchor."""
    readme = root / "README.md"
    if not readme.is_file():
        return []
    failures = []
    for line, destination in sorted(_links(_prose(readme.read_text(encoding="utf-8")))):
        if destination.startswith("#") or re.match(
            r"[a-zA-Z][a-zA-Z0-9+.-]*:", destination
        ):
            continue
        failures.append(
            f"README.md:{line}: relative link {destination!r}; PyPI shows this file, "
            "so use an absolute https://github.com/... URL"
        )
    return failures


def _commands(body: list[str], first: int) -> Iterator[tuple[int, str, int]]:
    """Yield (line, command, expected status) with continuations joined."""
    pending, start = "", 0
    for offset, raw in enumerate(body):
        line = raw.rstrip()
        if not pending:
            start = first + offset
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        command = (pending + line).strip()
        pending = ""
        if not command or command.startswith("#"):
            continue
        status = STATUS.search(command)
        expected = int(status[1]) if status else 0
        if status:
            command = command[: status.start()].rstrip()
        if not command.startswith(SKIPPED):
            yield start, command, expected


def failing_runnable_blocks(root: Path, timeout: float = 300.0) -> list[str]:
    """Run each ``bash runnable`` block in a fresh directory; report what fails."""
    failures = []
    for path in _markdown(root):
        for start, end, info, body in _fences(path.read_text(encoding="utf-8")):
            if not end or info.split()[:2] != ["bash", "runnable"]:
                continue
            with tempfile.TemporaryDirectory(prefix="docs check ") as work:
                for line, command, expected in _commands(body, start + 1):
                    result = subprocess.run(  # nosec B602 B607
                        command,
                        shell=True,
                        executable="/bin/bash",
                        cwd=work,
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                        env={**os.environ, "PYTHONPATH": ""},
                    )
                    if result.returncode != expected:
                        tail = (result.stderr or result.stdout).strip()[-300:]
                        failures.append(
                            f"{path.relative_to(root)}:{line}: `{command}` exited "
                            f"{result.returncode}, expected {expected}: {tail}"
                        )
                        break
    return failures


def main(argv: list[str] | None = None) -> int:
    """Check the repository containing this script."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-run", action="store_true", help="skip runnable blocks")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[1]
    failures = [
        *broken_links(root),
        *unclosed_fences(root),
        *relative_readme_links(root),
    ]
    if not args.no_run:
        failures += failing_runnable_blocks(root)
    for failure in failures:
        print(failure)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
