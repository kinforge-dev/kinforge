# Quick start timing

The README quick start has a goal and a measurement. They are separate on purpose:
the goal is a promise, the measurement is what one run did.

**Goal:** a new user with Python 3.10 or newer goes from `pip install kinforge` to
the failed shoulder check in under five minutes, on a normal connection.

## Measurement

`scripts/demo-workflow.sh` runs every command of the quick start and asserts each
result with `python -I`. It prints its own elapsed time, and
`scripts/check-distributions.sh` runs it against the built wheel and the sdist in
fresh virtual environments. To time the whole path by hand:

```bash
python -m build --wheel --outdir dist .
python -m venv env && env/bin/python -m pip install --no-cache-dir dist/kinforge-*.whl
PATH="$PWD/env/bin:$PATH" bash scripts/demo-workflow.sh
```

One run, 2026-12-13, built from the current checkout:

| Step | Time |
| --- | --- |
| `python -m venv` | 2.3 s |
| `pip install` of the wheel and its two dependencies, no cache | 2.6 s |
| the nine workflow steps (`init` to the broken variant) | 2.3 s |
| **Total** | **7.2 s** |

| | |
| --- | --- |
| Machine | Apple M3 Pro |
| OS | macOS 27.2.1 (arm64) |
| Python | 3.12.4 |
| pip | with network access to PyPI for `pydantic` and `defusedxml` |

The goal is five minutes and this run took seconds, but one run on one machine
does not show that the goal holds everywhere. A slow connection dominates the
install, a cold pip cache adds the download of the dependencies, and a CI
runner is slower than a laptop. Re-measure with the commands above on your own
machine, and read the elapsed seconds that the `Installed artifacts` CI jobs
print at the end of the workflow. The timing is not asserted anywhere, so a
slow run never fails a build.
