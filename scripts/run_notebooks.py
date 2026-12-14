"""Execute the notebooks in ``notebooks/`` and fail on the first error in each.

Needs the ``notebooks`` extra (``nbclient``, ``nbformat`` and a kernel). The
committed notebooks are never modified: each is executed from memory and the
outputs are discarded.

    python scripts/run_notebooks.py [NOTEBOOK ...]

A notebook that needs the network (the UR5e round trip downloads Universal
Robots' description) is reported as ``skipped`` when the download is unavailable,
unless ``KINFORGE_REQUIRE_NETWORK=1``, which turns the skip into a failure.
The exit status is 1 if any notebook failed and 0 otherwise.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOKS = ROOT / "notebooks"
CELL_TIMEOUT = 600
OFFLINE_MARKER = "Ur5eUnavailable"


def run(path: Path) -> tuple[str, str]:
    """Execute one notebook; return (``passed``, ``skipped`` or ``failed``, detail)."""
    import nbformat
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    notebook = nbformat.read(path, as_version=4)
    client = NotebookClient(
        notebook,
        timeout=CELL_TIMEOUT,
        kernel_name="python3",
        resources={"metadata": {"path": str(path.parent)}},
    )
    try:
        client.execute()
    except CellExecutionError as exc:
        text = str(exc)
        if (exc.ename == OFFLINE_MARKER or OFFLINE_MARKER in text) and os.environ.get(
            "KINFORGE_REQUIRE_NETWORK"
        ) != "1":
            return "skipped", "the UR5e description could not be downloaded"
        return "failed", text.strip().splitlines()[-1] + "\n" + text[-1500:]
    return "passed", ""


def main(argv: list[str] | None = None) -> int:
    """Run the named notebooks, or all of them."""
    names = argv if argv is not None else sys.argv[1:]
    paths = [Path(n) for n in names] or sorted(NOTEBOOKS.glob("*.ipynb"))
    if not paths:
        print("No notebooks found.")
        return 1
    failed = False
    for path in paths:
        started = time.monotonic()
        status, detail = run(path)
        print(f"{status:8} {path.name} ({time.monotonic() - started:.1f} s)")
        if detail:
            print(detail)
        failed = failed or status == "failed"
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
