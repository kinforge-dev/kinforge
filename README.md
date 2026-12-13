# Kinforge

[![CI](https://github.com/kinforge-dev/kinforge/actions/workflows/ci.yml/badge.svg)](https://github.com/kinforge-dev/kinforge/actions/workflows/ci.yml)

Kinforge is a compiler that generates robot and world models
(SDF / URDF) from structured, versioned JSON specifications.

It is designed to:
- separate *model intent* from *simulator formats*
- produce deterministic, testable output
- support multi-robot and multi-instance worlds
- evolve safely via schema versioning

---

## Why Kinforge?

URDF and SDF are:
- verbose
- error-prone
- hard to version
- difficult to refactor

Kinforge lets you describe **what the robot is**, not **how SDF is written**.

---

## Features

- Versioned JSON schemas (v0, v1)
- Canonical internal representation (IR)
- SDF exporter (Gazebo)
- URDF exporter (ROS-compatible)
- Deterministic output
- Frame support (`tool0`, mounts)
- Joint limits
- Default joint states (v1)
- Golden-file testing

---

## Installation

Kinforge requires Python 3.10 or newer. Building models needs no simulator.

```bash
pip install kinforge
```

For development:

```bash
git clone https://github.com/kinforge-dev/kinforge
cd kinforge
pip install -e .
```

## Shell Completion

Kinforge supports shell tab completion via `argcomplete`.

Run `kinforge completion [--shell bash|zsh]` to print the setup lines for your
shell (detected from `$SHELL` when omitted; bash if unknown). Without
`argcomplete` installed it also prints an install hint (still exit 0).

### Bash
```bash
pip install "kinforge[completion]"
activate-global-python-argcomplete
# or, per user, add to ~/.bashrc:
eval "$(register-python-argcomplete kinforge)"
```

### Zsh
```zsh
pip install "kinforge[completion]"
# add to ~/.zshrc:
autoload -U bashcompinit && bashcompinit
eval "$(register-python-argcomplete kinforge)"
```

## Command line

```bash
kinforge build FILE --out OUT.sdf|OUT.urdf [--format sdf|urdf]
kinforge validate FILE [--format text|json]   # compiles, writes nothing
kinforge diff BASE HEAD [--format text|markdown|json] [--units m|mm]
    [--length-tol M] [--angle-tol RAD] [--fail-on direct|derived|any] [--limit N]
kinforge completion [--shell bash|zsh]
```

Results go to stdout and logs go to stderr, so `validate --format json`
prints only the diagnostics array (`[]` when valid). Exit statuses:

| Status | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Invalid model or export failure |
| 2 | Usage error (bad arguments) |
| 3 | Internal error: one line on stderr; `--debug` or `KINFORGE_DEBUG=1` adds the traceback |
| 4 | `diff` found changes that match `--fail-on` (default `any`) |

`diff` lists direct authored edits first, then the bodies and frames they move,
grouped by instance. A malformed `BASE` or `HEAD` exits 1 with the diagnostics
labelled `base` or `head` on stderr and prints no report. Text and Markdown stop
at `--limit` rows (default 50) and say how many were left out; `--format json`
always holds every record, in metres and radians. Color is used only on a
terminal with `NO_COLOR` unset.

## Quick start

From the repository root, build the [industrial arm](examples/industrial_arm.json).

```bash
kinforge build examples/industrial_arm.json --out arm.sdf
```

This writes `arm.sdf` and the initial joint positions in
`arm.arm1.joint_states.json`. Use `--out arm.urdf` for URDF instead.
With Gazebo installed, inspect the generated SDF using `gz sdf -p arm.sdf`.

## Philosophy

Kinforge treats robot models as compiled artifacts, not hand-written XML.

It is designed to be:

- predictable

- composable

- testable

- extensible

## Schema Design

More read [here](docs/schema.md).

## Design Decisions

More read [here](docs/design.md).
