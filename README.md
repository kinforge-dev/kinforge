<div align="center">

# Kinforge

**Compile versioned JSON robot and world specifications into deterministic SDF 1.8, URDF, and joint-state files.**

[![CI](https://github.com/kinforge-dev/kinforge/actions/workflows/ci.yml/badge.svg)](https://github.com/kinforge-dev/kinforge/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/kinforge)](https://pypi.org/project/kinforge/)
[![Python 3.10–3.15](https://img.shields.io/badge/python-3.10--3.15-blue)](https://github.com/kinforge-dev/kinforge/blob/master/pyproject.toml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green)](https://github.com/kinforge-dev/kinforge/blob/master/LICENSE)

</div>

<div align="center">

<img src="https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/ur5e.gif" width="720" alt="The Universal Robots UR5e, read from its URDF and driven by Kinforge's forward kinematics">

*The Universal Robots UR5e, read from its URDF and driven by Kinforge's forward kinematics. Rendered from Universal Robots' BSD-3 licensed description: see the [third-party notices](https://github.com/kinforge-dev/kinforge/blob/master/docs/third-party-notices.md).*

</div>

## What is it?

Kinforge is an offline compiler for robot and workcell descriptions. It loads a JSON document in schema version `0.1`, `1.0` or `1.1` (`bodies`, `joints`, `frames`, `assemblies`, and `instances`), validates names, kinematic trees, and physical bounds into a canonical `CompiledModel`, and exports SDF 1.8, URDF, and per-instance `<stem>.<instance>.joint_states.json` sidecar files. With the optional viewer, `kinforge view` shows the result in 3D.

## Is it for me?

- **Yes, if** you maintain robot arms or multi-instance workcells in JSON and want validated, byte-reproducible SDF and URDF exports for review, CI checks, or downstream simulators.
- **You need** Python 3.10 or newer (tested in CI on CPython 3.10–3.15). Compiling and validating models requires no simulator, ROS installation, or network access.
- **It is not** a physics simulator, motion planner, controller framework, or closed-chain mechanism solver. Kinematic graphs must be forests of directed trees; sensors, Gazebo plugins, and ROS launch files stay in downstream tooling.

## What's different?

- **Templates, placements, and joint state stay separate:** reusable `assemblies` select subsets of `bodies` and `joints`, `instances` place them in a world with their own namespace and pose, and v1.0 `initial_joints` are written to JSON sidecar files instead of being embedded in structural XML.
- **Structured diagnostics before touching disk:** validation and compilation errors report sorted `KF1xx`–`KF4xx` diagnostic codes and RFC 6901 JSON pointers on stderr, or as a JSON array on stdout via `validate --format json`.
- **Deterministic, staged outputs:** XML elements and JSON keys are sorted by name, `-0.0` normalizes to `0.0`, generated XML is parsed back with `defusedxml` before writing, and sibling output files are staged and replaced atomically with rollback on failure.

## Installation

Install the released package from PyPI:

```bash
pip install kinforge
```

Optional shell tab completion (`argcomplete`):

```bash
pip install "kinforge[completion]"
```

### Try an example without a clone

The example models ship inside the package, with the component files they use. List them, copy one, then validate and inspect it:

```bash runnable
pip install kinforge
kinforge example
kinforge example industrial_arm --out models
kinforge validate models/industrial_arm.json
kinforge inspect models/industrial_arm.json --frame robot1/tool0 --relative-to robot1/base
```

From Python, `from kinforge import examples` gives `examples.names()`, `examples.read(name)` and `examples.copy(name, directory)`.

For a local checkout (includes `examples/`, `tests/fixtures/`, and changes merged since PyPI `1.1.1`, such as `validate`):

```bash
git clone https://github.com/kinforge-dev/kinforge.git
cd kinforge
python -m pip install -e .
```

## See it in 3D

Install the optional viewer and open a model in your browser, with a slider for every joint. It also opens real URDF robots, meshes included:

```bash
pip install "kinforge[viewer]"
kinforge view examples/industrial_arm.json
kinforge view robot.urdf --package my_description=path/to/my_description
```

The hero above is the Universal Robots UR5e. Its description is not part of this repository; [the viewer guide](https://github.com/kinforge-dev/kinforge/blob/master/docs/viewer.md) says how it is fetched and credited.

`kinforge view FILE --html OUT.html` writes a self-contained page that plays the joints from zero to their `initial_joints` and opens directly in a browser. See [the viewer guide](https://github.com/kinforge-dev/kinforge/blob/master/docs/viewer.md).

<div align="center">

<img src="https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/industrial_arm.gif" width="720" alt="The industrial arm example moving from zero to its initial joint positions">

*`examples/industrial_arm.json`: the joints move from zero to their `initial_joints`.*

</div>

<div align="center">

<img src="https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/ur5e_roundtrip.png" width="720" alt="The UR5e as read from its URDF (left) and as Kinforge exports it again (right), both drawn by viser's own URDF loader">

*The same UR5e twice: the original URDF and Kinforge's re-export, both drawn by viser's URDF loader. A test compares the world pose of each of the seven meshes.*

</div>

## A whole workcell

<div align="center">

<img src="https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/palletizing_cell.png" width="720" alt="A palletizing cell: two arms with grippers, an infeed and an outfeed roller conveyor on stands, two pallets and cartons">

*`examples/palletizing_cell/cell.json`: two arms, two conveyors, two pallets and seven cartons, drawn by `kinforge view`.*

</div>

The cell is built from five small, parameterized part files (an arm, a conveyor, a conveyor stand, a pallet, a carton) with the outfeed mated to the infeed and the cartons to what carries them, so no placement is typed in by hand. It ships with a deliberate regression: `cell_bad.json` slides the outfeed 120 mm toward an arm, `kinforge test` fails exactly one named clearance and says which placement to edit and by how much, and `cell_fixed.json` repairs it. [The walkthrough](https://github.com/kinforge-dev/kinforge/blob/master/examples/palletizing_cell/README.md) has the real output of each step.

## Forge a robot from a mesh

`kinforge forge` turns a mesh into a URDF or SDF with a mass, centre of mass and inertia
computed from the closed mesh:

```bash
kinforge forge --list-builtin
kinforge forge --builtin bracket --out bracket.urdf --density 2700 --view
kinforge forge part.stl --out part.urdf --units mm --density 7850
```

STL needs nothing extra; OBJ and DAE need `pip install "kinforge[mesh]"`. Without `--mass` or
`--density` the mass is marked approximate. See [the forge guide](https://github.com/kinforge-dev/kinforge/blob/master/docs/forge.md).

## Quick start

Kinforge ships a small two-arm demo, so nothing here needs a clone. This is the whole offline review workflow: look at a workcell, move one arm, see exactly what moved, see what a URDF could not hold, build, and watch a broken edit fail with its location. The commands run in CI against the built wheel (`scripts/demo-workflow.sh`), and the exit status comments are asserted.

```bash
pip install kinforge   # until the next release, from a clone: python -m pip install -e .
kinforge init demo
kinforge validate demo/dual_arm.json
kinforge inspect demo/dual_arm.json --frame right/marker --relative-to right/base
kinforge diff demo/dual_arm.json demo/dual_arm_moved.json --units mm   # exit status 4: changes found
kinforge check demo/dual_arm.json --target urdf                        # exit status 1: a URDF cannot hold this cell
kinforge build demo/dual_arm.json --out cell.sdf
kinforge build demo/dual_arm.json --out right.urdf --instance right
kinforge validate demo/dual_arm_broken_shoulder.json                   # exit status 1: broken on purpose
```

What you see (log lines trimmed):

```text
Wrote 4 demo files to demo
✔ demo/dual_arm.json is valid
  right/marker: owner=right attached_to=right/base xyz=(0.4, 0, 0) rpy=(0, 0, 0)
Kinforge diff: 1 direct change(s), 4 derived (lengths in mm)
  ~ instance right  pose/xyz/0: 2000 -> 2250 mm  [/instances/1/pose/xyz/0]
    right/marker moved  geometry (250, 0, 0) mm, 0 rad  <- instance/right/pose/xyz/0
error KF404 ...   error KF402 ...   error KF403 ...   warning KF405 ...
✔ Wrote cell.sdf
✔ Wrote right.urdf
❌ error KF201 /model/joints/0/parent: joint 'shoulder' parent 'missing_base' not found in bodies. Use a declared body name.
```

- `inspect` answers where the right marker sits relative to its own base, `[0.4, 0, 0]`, whatever the arm's placement or rotation.
- `diff` reports the one authored edit (the right arm placed 250 mm further along x) and the four bodies and frames it moves, grouped by instance. Nothing on the left arm appears. It exits 4 so CI can tell that something changed.
- `check` lists what the URDF target cannot represent exactly: URDF holds one robot, so the second instance, the instance pose and the several roots are errors, and frames, joint states and missing inertias are warnings. SDF holds the whole cell, so `build ... cell.sdf` works; a URDF needs `--instance` to pick one arm.
- The broken variant is the same workcell with the shoulder's `parent` changed to a body that does not exist. The error names the code, the field (`/model/joints/0/parent`) and the file.

`build` writes the SDF world (two isolated `<model>` entries, `left_arm` and `right`) and one `<stem>.<instance>.joint_states.json` sidecar per arm with its default `shoulder` angle in radians. How long the sequence takes, measured, is in [docs/quickstart-timing.md](https://github.com/kinforge-dev/kinforge/blob/master/docs/quickstart-timing.md).

## Notebooks

Three Jupyter notebooks run Kinforge end to end. Each opens in Colab and installs
Kinforge from this repository in its first cell.

| Notebook | What you do | Colab |
| --- | --- | --- |
| [`01_quickstart`](https://github.com/kinforge-dev/kinforge/blob/master/notebooks/01_quickstart.ipynb) | Load an example, validate it, inspect frames, build SDF and URDF | [![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kinforge-dev/kinforge/blob/master/notebooks/01_quickstart.ipynb) |
| [`02_urdf_roundtrip`](https://github.com/kinforge-dev/kinforge/blob/master/notebooks/02_urdf_roundtrip.ipynb) | Read the UR5e URDF, drive its joints, re-export it, check the poses and view it | [![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kinforge-dev/kinforge/blob/master/notebooks/02_urdf_roundtrip.ipynb) |
| [`03_review`](https://github.com/kinforge-dev/kinforge/blob/master/notebooks/03_review.ipynb) | `diff`, `lint` and `test` two revisions of a model | [![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kinforge-dev/kinforge/blob/master/notebooks/03_review.ipynb) |

To run them locally, `python -m pip install -e ".[notebooks]"` from a clone and open the
folder in JupyterLab. See the [notebooks guide](https://github.com/kinforge-dev/kinforge/blob/master/notebooks/README.md).

## Compare two URDF revisions

`kinforge diff` also compares native URDF files, by link and joint name, without a
Kinforge migration. Take the previous revision from Git and compare:

```bash
git show HEAD~1:robot.urdf > /tmp/base.urdf
kinforge diff /tmp/base.urdf robot.urdf
```

A changed joint limit, origin, axis, type, mass or primitive size is a direct edit with
its unit, and a changed joint origin lists the links it moves. URDF content that
Kinforge does not read (`<gazebo>`, `<transmission>`, `<mimic>`, `<dynamics>`,
and so on) is listed as coverage: when either file has some and no change matched, the
exit status is 7, not 0, because equivalence cannot be proven. Status 4 still means
changes were found. Add `--allow-partial` for files with `continuous` joints.

## Compare two SDF revisions

`kinforge diff` also compares two `.sdf` files (a world, or one model) as placed models,
without importing them:

```bash
git show HEAD~1:world.sdf > /tmp/base.sdf   # includes resolve next to the file
kinforge diff /tmp/base.sdf world.sdf
```

Models and `<include>`s are matched by name. A moved model is a direct edit with its
unit; links, joints and frames that appear or disappear are listed. What is inside a
model is **not** read: if the included file or an inline model changes, the report has
one `opaque-content` record with the two digests and no invented detail. An include
that cannot be followed (missing, remote, outside the file's directory) leaves the
comparison partial: with no other change the exit status is 7, not 0. Status 4 means
changes were found. See [build outputs](https://github.com/kinforge-dev/kinforge/blob/master/docs/build-outputs.md#comparing-sdf-files).

## Command line

Pass `--debug` (before or after the subcommand) or set `KINFORGE_DEBUG=1` to print full tracebacks on internal errors. Results are written to stdout; progress and error messages go to stderr.

| Command | Arguments | Description |
| --- | --- | --- |
| `kinforge build` | `INPUT --out OUT [--format {sdf,urdf}] [--instance INSTANCE] [--strict [--allow FEATURE]...] [--frozen [--lock PATH]]` | Compile `INPUT` and write `.sdf` or `.urdf` plus `<stem>.<instance>.joint_states.json` sidecars for instances with `initial_joints`. `--strict` fails before writing on target capability findings (see below) |
| `kinforge check` | `INPUT --target {sdf,urdf} [--format {text,json}]` | Report what the target cannot represent exactly, without writing files (`json` prints only the diagnostics JSON array on stdout) |
| `kinforge validate` | `INPUT [--format {text,json}]` | Load and compile `INPUT` without writing files (`json` prints only the diagnostics JSON array on stdout, `[]` when valid) |
| `kinforge inspect` | `INPUT [--allow-partial] [--frame NAME] [--relative-to NAME] [--state {default,zero}] [--set JOINT=VALUE ...] [--format {text,json}]` | Report ownership, joint state and body and frame poses without writing files; `INPUT` may be a pre-expanded `.urdf` file (see [URDF import](https://github.com/kinforge-dev/kinforge/blob/master/docs/urdf-import.md); `--allow-partial` imports joints outside the subset with a warning); names may be local (an ambiguous one is KF207) and `json` prints only the report |
| `kinforge diff` | `BASE HEAD [--from {json,urdf,sdf}] [--allow-partial] [--out PATH] [--format {text,markdown,json}] [--units {m,mm}] [--length-tol M] [--angle-tol RAD] [--relative-tol R] [--fail-on {direct,derived,any}] [--limit N]` | Compare two models: direct authored edits first, then the bodies and frames they move, grouped by instance; exits 4 when changes match `--fail-on`; for two `.urdf` files it compares links and joints by name, and for two `.sdf` files placed models by name with an `opaque-content` change for what is inside; either exits 7 when nothing matched but an input was only partly read |
| `kinforge test` | `SUITE... [-k PATTERN] [--format {text,json}] [--junit PATH] [--json PATH] [--allow-unknown] [--allow-empty]` | Run [assertion suites](https://github.com/kinforge-dev/kinforge/blob/master/docs/assertions.md) against their models and report the results; exits 5 when an assertion fails and 6 when no test is collected |
| `kinforge lint` | `INPUT [--config CONFIG] [--format {text,json}] [--warnings-as-errors]` | Report advisory `KFL5xx` findings on a valid model without writing files; exits 1 on error-severity findings (or any finding with `--warnings-as-errors`) |
| `kinforge lock` | `INPUT [--lock PATH]` | Write or refresh `<stem>.lock.json`: SHA-256 of the document, its component files and its local meshes (see [the lock format](https://github.com/kinforge-dev/kinforge/blob/master/docs/lock.md)) |
| `kinforge component` | `pack DIR --out FILE`, `unpack FILE --out DIR [--sha256 D]`, `check ARCHIVE_OR_DIR [--sha256 D] [--allow-unlicensed]` | Pack a component package into a deterministic archive, verify and unpack one, or check an archive or unpacked package (digests, lock, fixture poses, licence entries); see [the archive format](https://github.com/kinforge-dev/kinforge/blob/master/docs/component-archive.md) |
| `kinforge example` | `[NAME] [--out DIR] [--force]` | List the packaged example models, or copy one (default folder `.`) so that a Python-only install can try `validate` and `inspect` without a clone; refuses to overwrite unless `--force` is given |
| `kinforge init` | `DIR [--force]` | Copy the dual-arm demo models (baseline, moved and two broken variants) into `DIR`, creating it if needed; refuses to overwrite existing files unless `--force` is given |
| `kinforge forge` | `[INPUT] [--builtin NAME] [--list-builtin] [--out FILE] [--format {urdf,sdf}] [--name NAME] [--units {m,mm}] [--scale SCALE] [--mass KG \| --density D] [--collision {mesh,box}] [--force] [--strict] [--view] [--instance INSTANCE]` | Write a one-link URDF or SDF from an STL, OBJ or DAE mesh (or a built-in mesh, or a JSON model) with mass properties from the mesh volume; see [the forge guide](https://github.com/kinforge-dev/kinforge/blob/master/docs/forge.md) |
| `kinforge view` | `INPUT [--port N] [--package NAME=DIR ...] [--html OUT]` | Show a Kinforge JSON model or a pre-expanded `.urdf` file in 3D in a browser with a slider per joint (`--package` resolves `package://NAME/` meshes), or write a self-contained animated page with `--html`; needs `pip install "kinforge[viewer]"` (otherwise prints a hint and exits 2) |
| `kinforge completion` | `[--shell {bash,zsh}]` | Print shell-completion setup lines for `~/.bashrc` or `~/.zshrc` (detects `$SHELL` when omitted; prints an install hint if `argcomplete` is not installed) |
| `kinforge migrate` | `FILE [--to {1.0,1.1}] [--out OUT \| --in-place] [--check] [--format {text,json}]` | Migrate a document to a newer schema version, rewriting only the `"version"` value so that key order, spacing and number spelling stay as written; prints the result to stdout and the report to stderr by default (`--check` exits 1 if migration is needed, 0 if the file is current, and writes nothing; a file already at `1.0` or newer is left alone, and only an explicit `--to` naming the version the file has is refused with `KF116`) |

### Exit statuses

| Status | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Invalid model, export failure, or `migrate --check` found changes (diagnostics on stderr) |
| 2 | Usage error from argument parsing |
| 3 | Internal error: a single stderr line, or a traceback with `--debug` or `KINFORGE_DEBUG=1` |
| 4 | `diff` found changes that match `--fail-on` (default `any`) |
| 5 | `test`: an assertion failed (an input error is 1) |
| 6 | `test`: no test was collected (unless `--allow-empty`) |
| 7 | `diff` of URDF or SDF files: nothing matched, but an input was only partly read, so "no change" is unproven |

`diff` lists direct authored edits first, then the bodies and frames they move,
grouped by instance. A malformed `BASE` or `HEAD` exits 1 with the diagnostics
labelled `base` or `head` on stderr and prints no report. Text and Markdown stop
at `--limit` rows (default 50) and say how many were left out; `--format json`
always holds every record, in metres and radians. Color is used only on a
terminal with `NO_COLOR` unset.

`kinforge lint` also exits 1 when an error-severity finding remains (with `--warnings-as-errors`, any finding). Then the report is on stdout; an invalid model or configuration exits 1 with an empty stdout and the diagnostic on stderr.

### Target capabilities

SDF and URDF cannot represent every model exactly, for example a URDF has no
place for instance poses. `kinforge check FILE --target sdf|urdf` lists what
the target would drop or change and exits 1 if any finding is an error. Like
`validate`, `check --format json` prints only a diagnostics array on stdout,
including when the model is invalid.

`kinforge build --strict` fails before writing anything on any finding. Pass
`--allow FEATURE` (repeatable, requires `--strict`) to accept a feature. For URDF output only the findings about the robot chosen with `--instance` count. See
[docs/target-capabilities.md](https://github.com/kinforge-dev/kinforge/blob/master/docs/target-capabilities.md) for the features.

## Documentation and project files

- [JSON schema reference (`0.1`, `1.0` and `1.1`)](https://github.com/kinforge-dev/kinforge/blob/master/docs/schema.md)
- [Architecture and compiler design](https://github.com/kinforge-dev/kinforge/blob/master/docs/design.md)
- [Pose, RPY, and forward kinematics conventions](https://github.com/kinforge-dev/kinforge/blob/master/docs/transforms.md)
- [Diagnostic codes (`KF1xx`–`KF4xx`) and JSON pointers](https://github.com/kinforge-dev/kinforge/blob/master/docs/diagnostics.md)
- [Notebooks: quickstart, URDF round trip, review](https://github.com/kinforge-dev/kinforge/blob/master/notebooks/README.md)
- [3D viewer and media regeneration](https://github.com/kinforge-dev/kinforge/blob/master/docs/viewer.md)
- [Deterministic build outputs and atomic replacement](https://github.com/kinforge-dev/kinforge/blob/master/docs/build-outputs.md)
- [Releasing: the rehearsal, checklist and rollback](https://github.com/kinforge-dev/kinforge/blob/master/docs/releasing.md)
- [Contributing guide](https://github.com/kinforge-dev/kinforge/blob/master/CONTRIBUTING.md)
- [Contribution workflow and checks for agents and new contributors](https://github.com/kinforge-dev/kinforge/blob/master/AGENTS.md)
- [Changelog](https://github.com/kinforge-dev/kinforge/blob/master/CHANGELOG.md)
- [Security policy](https://github.com/kinforge-dev/kinforge/blob/master/SECURITY.md)
- [Code of Conduct](https://github.com/kinforge-dev/kinforge/blob/master/CODE_OF_CONDUCT.md)
- [Citation metadata](https://github.com/kinforge-dev/kinforge/blob/master/CITATION.cff)
- [Maintainer guide](https://github.com/kinforge-dev/kinforge/blob/master/MAINTAINING.md)

## License

Copyright 2025-2026 Shahwaz Khan and the Kinforge contributors. Licensed under the [Apache License 2.0](https://github.com/kinforge-dev/kinforge/blob/master/LICENSE); see also [NOTICE](https://github.com/kinforge-dev/kinforge/blob/master/NOTICE).
