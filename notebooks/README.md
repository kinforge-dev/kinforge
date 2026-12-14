# Notebooks

Three notebooks that run Kinforge end to end. Each opens in Colab (the badge in its first cell)
and installs Kinforge from this repository when it is missing.

| Notebook | What you do | Needs |
| --- | --- | --- |
| [`01_quickstart.ipynb`](01_quickstart.ipynb) | Load an example, validate it, inspect frames, build SDF and URDF, forge a robot from a mesh. Forges a bracket from a built-in mesh with `kinforge forge` and reads its mass properties back. | nothing beyond Kinforge |
| [`02_urdf_roundtrip.ipynb`](02_urdf_roundtrip.ipynb) | Read the UR5e URDF, drive its joints, re-export it, check the link poses against an independent loader and view it in 3D. | network once (about 20 MB, pinned commit and SHA-256), the `notebooks` extra |
| [`03_review.ipynb`](03_review.ipynb) | `diff`, `lint` and `test` two revisions of the demo workcell. | nothing beyond Kinforge |

## Run them locally

```bash
python -m pip install -e ".[notebooks]"
jupyter lab notebooks/      # or open the folder in VS Code
```

The `notebooks` extra adds the viewer (`viser`, `pycollada`), `xacro`, `yourdfpy` and the
tools to execute notebooks (`ipykernel`, `nbclient`, `nbformat`). It is optional: the core
package does not depend on any of it.

## Conventions

- **No committed outputs.** The pre-commit hook `nbstripout` removes outputs and execution
  counts, and `tests/test_notebooks.py` fails if any remain. Run a notebook, but do not commit
  its results.
- **They run top to bottom.** CI executes every notebook with `python scripts/run_notebooks.py`
  (the `Notebooks` job); the UR5e one is skipped, and reported as skipped, when the download
  is unavailable, unless `KINFORGE_REQUIRE_NETWORK=1`.
- The UR5e description is BSD-3-Clause, Copyright (c) Universal Robots A/S and its authors.
  Nothing downloaded is committed; see [`docs/third-party-notices.md`](../docs/third-party-notices.md).
