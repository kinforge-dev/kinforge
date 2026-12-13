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
kinforge build FILE --out OUT.sdf|OUT.urdf [--format sdf|urdf] [--strict [--allow FEATURE]...]
kinforge check FILE --target sdf|urdf [--format text|json]   # writes nothing
kinforge validate FILE [--format text|json]   # compiles, writes nothing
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

### Target capabilities

SDF and URDF cannot represent every model exactly, for example a URDF has no
place for instance poses. `kinforge check FILE --target sdf|urdf` lists what
the target would drop or change and exits 1 if any finding is an error. Like
`validate`, `check --format json` prints only a diagnostics array on stdout,
including when the model is invalid.

`kinforge build --strict` fails before writing anything on any finding. Pass
`--allow FEATURE` (repeatable, requires `--strict`) to accept a feature. See
[docs/target-capabilities.md](docs/target-capabilities.md) for the features.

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
