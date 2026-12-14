<div align="center">

# Kinforge

**Compile versioned JSON robot and world specifications into deterministic SDF 1.8, URDF, and joint-state files.**

[![CI](https://github.com/kinforge-dev/kinforge/actions/workflows/ci.yml/badge.svg)](https://github.com/kinforge-dev/kinforge/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/kinforge)](https://pypi.org/project/kinforge/)
[![Python 3.10–3.15](https://img.shields.io/badge/python-3.10--3.15-blue)](https://github.com/kinforge-dev/kinforge/blob/master/pyproject.toml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green)](https://github.com/kinforge-dev/kinforge/blob/master/LICENSE)

</div>

<div align="center">

![The Universal Robots UR5e, read from its URDF and driven by Kinforge's forward kinematics](https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/ur5e.gif)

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

![The industrial arm example moving from zero to its initial joint positions](https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/industrial_arm.gif)

![Two arms from examples/dual_arm.json, one per instance](https://raw.githubusercontent.com/kinforge-dev/kinforge/master/docs/assets/dual_arm.png)

## Quick start

From the repository root with Kinforge installed in your active Python 3.10+ environment, build the two-arm workcell in [`examples/dual_arm.json`](https://github.com/kinforge-dev/kinforge/blob/master/examples/dual_arm.json) to SDF and URDF and list the generated files:

```bash
python -m kinforge.cli build examples/dual_arm.json --out cell.sdf
python -m kinforge.cli build examples/dual_arm.json --out cell.urdf
ls -1 cell.*
```

Output:

```text
✔ Wrote cell.sdf
✔ Wrote cell.urdf
cell.left_arm.joint_states.json
cell.right.joint_states.json
cell.sdf
cell.urdf
```

`cell.sdf` writes an SDF 1.8 `<world>` containing two isolated `<model>` entries (`left_arm` under namespace `left` and `right` under namespace `right`). `cell.urdf` writes `<robot name="cell">`, and the two `.joint_states.json` sidecars record each arm's `shoulder` default angle in radians.

Check a valid model and an intentionally broken fixture ([`tests/fixtures/dual_arm_broken.json`](https://github.com/kinforge-dev/kinforge/blob/master/tests/fixtures/dual_arm_broken.json), where frame `marker` attaches to undeclared body `missing_base`) without writing files:

```bash
python -m kinforge.cli validate examples/dual_arm.json
echo "exit: $?"
python -m kinforge.cli validate tests/fixtures/dual_arm_broken.json
echo "exit: $?"
```

Output:

```text
✔ examples/dual_arm.json is valid
exit: 0
❌ error KF201 /model/frames/1/attached_to: frame 'marker' attached_to 'missing_base' not found in bodies. Use a declared body name.
exit: 1
```

## Compare two URDF revisions

`kinforge diff` also compares native URDF files, by link and joint name, without a
Kinforge migration. Take the previous revision from Git and compare:

```bash
git show HEAD~1:robot.urdf > /tmp/base.urdf
kinforge diff /tmp/base.urdf robot.urdf
```

A changed joint limit, origin, axis, type, mass or primitive size is a direct edit with
its unit, and a changed joint origin lists the links it moves. URDF content that
Kinforge does not read (`<gazebo>`, `<transmission>`, effort and velocity, and so
on) is listed as coverage: when either file has some and no change matched, the
exit status is 7, not 0, because equivalence cannot be proven. Status 4 still means
changes were found. Add `--allow-partial` for files with `continuous` joints.

## Command line

Pass `--debug` (before or after the subcommand) or set `KINFORGE_DEBUG=1` to print full tracebacks on internal errors. Results are written to stdout; progress and error messages go to stderr.

| Command | Arguments | Description |
| --- | --- | --- |
| `kinforge build` | `INPUT --out OUT [--format {sdf,urdf}] [--strict [--allow FEATURE]...]` | Compile `INPUT` and write `.sdf` or `.urdf` plus `<stem>.<instance>.joint_states.json` sidecars for instances with `initial_joints`. `--strict` fails before writing on target capability findings (see below) |
| `kinforge check` | `INPUT --target {sdf,urdf} [--format {text,json}]` | Report what the target cannot represent exactly, without writing files (`json` prints only the diagnostics JSON array on stdout) |
| `kinforge validate` | `INPUT [--format {text,json}]` | Load and compile `INPUT` without writing files (`json` prints only the diagnostics JSON array on stdout, `[]` when valid) |
| `kinforge inspect` | `INPUT [--allow-partial] [--frame NAME] [--relative-to NAME] [--state {default,zero}] [--set JOINT=VALUE ...] [--format {text,json}]` | Report ownership, joint state and body and frame poses without writing files; `INPUT` may be a pre-expanded `.urdf` file (see [URDF import](https://github.com/kinforge-dev/kinforge/blob/master/docs/urdf-import.md); `--allow-partial` imports joints outside the subset with a warning); names may be local (an ambiguous one is KF207) and `json` prints only the report |
| `kinforge diff` | `BASE HEAD [--from {json,urdf}] [--allow-partial] [--out PATH] [--format {text,markdown,json}] [--units {m,mm}] [--length-tol M] [--angle-tol RAD] [--fail-on {direct,derived,any}] [--limit N]` | Compare two models: direct authored edits first, then the bodies and frames they move, grouped by instance; exits 4 when changes match `--fail-on`; for two `.urdf` files it compares links and joints by name and exits 7 when nothing matched but an input was only partly read |
| `kinforge test` | `SUITE... [-k PATTERN] [--format {text,json}] [--junit PATH] [--json PATH] [--allow-unknown] [--allow-empty]` | Run [assertion suites](https://github.com/kinforge-dev/kinforge/blob/master/docs/assertions.md) against their models and report the results; exits 5 when an assertion fails and 6 when no test is collected |
| `kinforge example` | `[NAME] [--out DIR] [--force]` | List the packaged example models, or copy one (default folder `.`) so that a Python-only install can try `validate` and `inspect` without a clone; refuses to overwrite unless `--force` is given |
| `kinforge init` | `DIR [--force]` | Copy the dual-arm demo models (baseline, moved and two broken variants) into `DIR`, creating it if needed; refuses to overwrite existing files unless `--force` is given |
| `kinforge view` | `INPUT [--port N] [--package NAME=DIR ...] [--html OUT]` | Show a Kinforge JSON model or a pre-expanded `.urdf` file in 3D in a browser with a slider per joint (`--package` resolves `package://NAME/` meshes), or write a self-contained animated page with `--html`; needs `pip install "kinforge[viewer]"` (otherwise prints a hint and exits 2) |
| `kinforge completion` | `[--shell {bash,zsh}]` | Print shell-completion setup lines for `~/.bashrc` or `~/.zshrc` (detects `$SHELL` when omitted; prints an install hint if `argcomplete` is not installed) |
| `kinforge migrate` | `INPUT [--to 1.0] [--out OUT \| --in-place] [--check] [--format {text,json}]` | Migrate a document to schema `1.0`, preserving key order; prints the result to stdout and the report to stderr by default (`--check` exits 1 if migration is needed and writes nothing) |

<!-- Add the `kinforge inspect` subcommand row to the command table above when #24 lands. -->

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
| 7 | `diff` of URDF files: nothing matched, but a side had content outside the compared subset, so "no change" is unproven |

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

- [JSON schema reference (`0.1` and `1.0`)](https://github.com/kinforge-dev/kinforge/blob/master/docs/schema.md)
- [Architecture and compiler design](https://github.com/kinforge-dev/kinforge/blob/master/docs/design.md)
- [Pose, RPY, and forward kinematics conventions](https://github.com/kinforge-dev/kinforge/blob/master/docs/transforms.md)
- [Diagnostic codes (`KF1xx`–`KF4xx`) and JSON pointers](https://github.com/kinforge-dev/kinforge/blob/master/docs/diagnostics.md)
- [3D viewer and media regeneration](https://github.com/kinforge-dev/kinforge/blob/master/docs/viewer.md)
- [Deterministic build outputs and atomic replacement](https://github.com/kinforge-dev/kinforge/blob/master/docs/build-outputs.md)
- [Contributing guide](https://github.com/kinforge-dev/kinforge/blob/master/CONTRIBUTING.md)
- [Contribution workflow and checks for agents and new contributors](https://github.com/kinforge-dev/kinforge/blob/master/AGENTS.md)
- [Changelog](https://github.com/kinforge-dev/kinforge/blob/master/CHANGELOG.md)
- [Security policy](https://github.com/kinforge-dev/kinforge/blob/master/SECURITY.md)
- [Code of Conduct](https://github.com/kinforge-dev/kinforge/blob/master/CODE_OF_CONDUCT.md)
- [Citation metadata](https://github.com/kinforge-dev/kinforge/blob/master/CITATION.cff)
- [Maintainer guide](https://github.com/kinforge-dev/kinforge/blob/master/MAINTAINING.md)

## License

Copyright 2025-2026 Shahwaz Khan and the Kinforge contributors. Licensed under the [Apache License 2.0](https://github.com/kinforge-dev/kinforge/blob/master/LICENSE); see also [NOTICE](https://github.com/kinforge-dev/kinforge/blob/master/NOTICE).
