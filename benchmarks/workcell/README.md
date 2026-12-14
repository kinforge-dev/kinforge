# Dual-arm workcell benchmark fixtures

This directory holds equivalent baseline definitions of the asymmetric two-arm workcell in [`examples/dual_arm.json`](../../examples/dual_arm.json) and the comparative study protocol ([`PROTOCOL.md`](PROTOCOL.md)) for KF-024.

## Fixtures and target versions

All three specifications use metres, kilograms, radians, and $\text{kg}\cdot\text{m}^2$, right-handed coordinates, and the reference geometry and poses documented in [`examples/README.md`](../../examples/README.md#dual-arm-workcell):

| Workflow | File | Target format / version | Initial joint state (`left = +π/2`, `right = -π/2` rad) |
| --- | --- | --- | --- |
| Kinforge | [`examples/dual_arm.json`](../../examples/dual_arm.json) | Kinforge JSON schema `1.0` | Declared in `instances[*].initial_joints`; emitted to `.joint_states.json` sidecars |
| Native SDF | [`native/dual_arm.sdf`](native/dual_arm.sdf) | Hand-written **SDFormat 1.8** (`<sdf version="1.8">`) | Noted in XML comments (SDFormat 1.8 has no declarative initial joint state element) |
| Xacro URDF | [`xacro/dual_arm.urdf.xacro`](xacro/dual_arm.urdf.xacro) | URDF with one `xacro:macro` (`arm`) invoked twice | Noted in XML comments (URDF has no declarative initial joint state element) |

### SDFormat 1.8 pose convention

[`native/dual_arm.sdf`](native/dual_arm.sdf) follows standard SDFormat 1.8 pose-frame semantics rather than Kinforge's lowered exporter output:

- Each `<model>` (`left` and `right`) has its `<pose>` expressed in `<world>`.
- Each `<link>` (`base` at `0 0 0 0 0 0`, `arm_link` at `0 0 0.05 0 0 0`) has its `<pose>` expressed in its enclosing `<model>` frame (`__model__`).
- Each `<joint>` (`shoulder` at `0 0 0 0 0 0`) has its `<pose>` expressed in its `<child>` link frame (`arm_link`).
- Each `<frame>` (`tool0` attached to `arm_link`, `marker` attached to `base`) uses native SDFormat `<frame attached_to="...">` elements rather than synthetic massless links.

## How to install and run each tool

Run commands from the repository root.

### 1. Kinforge (offline Python)

Install in a Python 3.10+ virtual environment:

```bash
python -m pip install -e ".[test]"
```

Validate, build, and run the automated fixture equivalence checks:

```bash
python -m kinforge.cli validate examples/dual_arm.json
out=$(mktemp -d)
python -m kinforge.cli build examples/dual_arm.json --out "$out/cell.sdf"
python -m kinforge.cli build examples/dual_arm.json --out "$out/cell.urdf"
python -m pytest tests/test_benchmark_fixtures.py -q
```

[`tests/test_benchmark_fixtures.py`](../../tests/test_benchmark_fixtures.py) parses `native/dual_arm.sdf` with `defusedxml`, composes every link, joint, and frame pose under SDFormat 1.8 semantics using `kinforge.model.pose.Transform`, and checks every coordinate and orientation row in [`examples/README.md`](../../examples/README.md#reference-coordinates) to `1e-9` m.

### 2. Native SDFormat 1.8 (`libsdformat` / Gazebo CLI)

Offline XML well-formedness and SDFormat 1.8 pose composition are verified in CI by `pytest tests/test_benchmark_fixtures.py` without requiring Gazebo.

To run external `libsdformat` schema and frame-graph checks locally, install Gazebo tools (`gz-harmonic` / `libsdformat14` via apt on Ubuntu or Homebrew on macOS, or any `libsdformat` CLI supporting SDF 1.8+) and run:

```bash
gz sdf -k benchmarks/workcell/native/dual_arm.sdf
gz sdf -p benchmarks/workcell/native/dual_arm.sdf
```

### 3. Xacro and URDF tools

Install `xacro` (and optionally `urdfdom` for `check_urdf`), for example via ROS 2 (`sudo apt install ros-jazzy-xacro liburdfdom-tools`) or a Python environment providing the `xacro` module:

```bash
out=$(mktemp -d)
xacro benchmarks/workcell/xacro/dual_arm.urdf.xacro -o "$out/dual_arm.urdf"
check_urdf "$out/dual_arm.urdf"
```

When `xacro` is importable in Python, `python -m pytest tests/test_benchmark_fixtures.py -q` automatically expands `xacro/dual_arm.urdf.xacro` and verifies its kinematic chain against the same `1e-9` m reference coordinates; otherwise that test skips cleanly with a reason.

## Results

No real trial has run. See [`RESULTS.md`](RESULTS.md) for the status, how to record and analyse trials with [`scripts/analyze_benchmark.py`](../../scripts/analyze_benchmark.py), and what still needs real reviewers.
