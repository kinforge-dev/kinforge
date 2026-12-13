# Comparative workcell authoring and review protocol

This document defines the human comparison protocol for KF-024 (issue #30) comparing structured authoring in Kinforge against hand-maintained SDFormat 1.8 ([`native/dual_arm.sdf`](native/dual_arm.sdf)) and URDF Xacro ([`xacro/dual_arm.urdf.xacro`](xacro/dual_arm.urdf.xacro)). It contains the procedure and scoring rules only; no user trials have been conducted in this file.

## Design and counterbalancing

Each participant completes the same four workcell tasks in two workflows during one session:

- **Workflow A (Baseline):** native SDFormat 1.8 (`sdf`) or URDF Xacro (`xacro`), fixed per cohort before recruitment according to the participant's primary target ecosystem (Gazebo vs ROS).
- **Workflow B (Kinforge):** Kinforge JSON (`kinforge`) using `kinforge validate`, `kinforge build`, and offline inspection.

To control for learning and fatigue, participants are assigned to an **AB/BA counterbalanced order** in alternating sequence upon enrollment (`P01` → `AB`, `P02` → `BA`, `P03` → `AB`, `P04` → `BA`, and so on):

- **`AB`:** complete Tasks 1–4 in Workflow A, then isomorphic Tasks 1–4 in Workflow B.
- **`BA`:** complete Tasks 1–4 in Workflow B, then isomorphic Tasks 1–4 in Workflow A.

Between the first and second pass, apply the isomorphic spatial variant noted in each task below (mirroring the second placement to `(0, 2, 0)` m or shifting an attachment name) so participants must compute or inspect the second pass rather than recalling numbers from memory.

## Separating setup time from task time

Record **setup time (`setup_seconds`)** separately from **task time (`task_seconds`)** for each workflow:

1. **Setup phase (`setup_seconds`):** starts when the participant opens the clean environment instructions in [`README.md`](README.md) for the current workflow and stops once they run one smoke check (`kinforge --help`, `gz sdf -k` or XML check, or `xacro --help`) on the unmodified starter file. Task prompts remain hidden during setup. If setup fails after 15 minutes, record `error_kind=tooling_setup` and provide a pre-configured shell so task measurement can still proceed if possible.
2. **Task phase (`task_seconds`):** measured per task (`T1`–`T4`). The timer starts when the participant reveals the task prompt and stops when they commit or submit their edited file and written coordinate/location answer. Each task has a 15-minute cap.

## Tasks

All baseline tasks start from the geometry and frame conventions of [`examples/dual_arm.json`](../../examples/dual_arm.json) and its reference table in [`examples/README.md`](../../examples/README.md#reference-coordinates).

### Task 1 — Add a second arm (`add_second_arm`)

- **Starter input:** a single-arm version of the workcell containing only the `left` placement at `(0, 0, 0)` m with yaw `0` rad.
- **Prompt (Pass 1 canonical):** add a second instance (`right`) of the same arm placed at world `(2, 0, 0)` m with roll `0`, pitch `0`, yaw `+π/2` rad (`1.5707963267948966` rad) and default shoulder angle `-π/2` rad (or documented/sidecar equivalent for formats without embedded joint state). Report the world translation of `right/marker` and `right/tool0`, and the world unit direction of `right/tool0`'s `+X` axis at the default shoulder angle.
  - *Isomorphic Pass 2 variant:* place `right` at `(0, 2, 0)` m with yaw `-π/2` rad and default shoulder `+π/2` rad (expected `right/marker` `(0, 1.6, 0)` m; `right/tool0` `(0, 2, 0.25)` m facing world `+X` `(1, 0, 0)`).
- **Canonical reference answer:** model validates without collision of link/joint/frame identifiers; `right/marker` in `world` = `(2, 0.4, 0)` m; `right/tool0` in `world` = `(2, 0, 0.25)` m; `right/tool0` `+X` direction at default state = `(1, 0, 0)`.

### Task 2 — Rotate one base (`rotate_base`)

- **Starter input:** the valid two-arm baseline workcell (`dual_arm`).
- **Prompt (Pass 1 canonical):** rotate `right` base in place at `(2, 0, 0)` m from yaw `+π/2` rad to yaw `π` rad (`3.141592653589793` rad), keeping all local link, joint, and frame offsets unchanged. Validate the updated workcell and report the new translation of `right/marker` in `world` and relative to `left/marker`.
  - *Isomorphic Pass 2 variant:* rotate `right` base at `(2, 0, 0)` m to yaw `-π/2` rad (`-1.5707963267948966` rad) (expected `right/marker` in `world` = `(2, -0.4, 0)` m; in `left/marker` = `(1.6, -0.4, 0)` m).
- **Canonical reference answer:** updated model validates; `right/marker` in `world` = `(1.6, 0, 0)` m; `right/marker` in `left/marker` = `(1.2, 0, 0)` m with relative yaw `π` rad (`±π` equivalent).

### Task 3 — Locate the broken endpoint (`locate_broken_endpoint`)

- **Starter input:** a defective two-arm specification containing one invalid parent/body reference (for Kinforge, [`tests/fixtures/dual_arm_broken.json`](../../tests/fixtures/dual_arm_broken.json), where `marker` attaches to `missing_base`; for SDF or Xacro, an equivalent broken attachment/parent link name).
- **Prompt:** without running a full physics simulator, identify the exact element/path and unresolved target name causing the broken kinematic link or frame attachment, repair it to attach to `base`, and verify that the repaired file passes validation.
  - *Isomorphic Pass 2 variant:* break the `shoulder` child reference (`missing_arm_link`) instead of `marker`'s attachment.
- **Canonical reference answer:** names `marker` (or `/model/frames/1/attached_to` in Kinforge) and `missing_base`, repairs the attachment to `base`, and passes validation with zero remaining errors.

### Task 4 — Report `right/marker` in `right/base` (`report_relative_pose`)

- **Starter input:** the unmodified two-arm baseline workcell (`dual_arm`).
- **Prompt (Pass 1 canonical):** inspect the baseline workcell and report (a) the translation `(x, y, z)` in metres and relative yaw in radians of `right/marker` expressed in the `right/base` frame, and (b) the translation and relative yaw of `right/marker` expressed in `left/marker`.
  - *Isomorphic Pass 2 variant:* report `left/tool0` expressed in `left/base` at the default shoulder angle `+π/2` rad (`(0, 0, 0.25)` m, relative yaw `+π/2` rad) and `right/base` expressed in `left/marker` (`(1.6, 0, 0)` m, relative yaw `+π/2` rad).
- **Canonical reference answer:** `right/marker` in `right/base` = `(0.4, 0, 0)` m, relative yaw `0` rad; `right/marker` in `left/marker` = `(1.6, 0.4, 0)` m, relative yaw `+π/2` rad (`1.5707963267948966` rad).

## Measures and scoring rules

Record one row per `(participant_id, tool, task)` trial with the following columns:

| Column | Type / allowed values | Definition |
| --- | --- | --- |
| `participant_id` | Anonymous string (`P01`, `P02`, ...) | De-identified participant label; keep no personal identifiers in repository files |
| `tool` | `kinforge`, `sdf`, `xacro` | Workflow under test |
| `task` | `add_second_arm`, `rotate_base`, `locate_broken_endpoint`, `report_relative_pose` | Task identifier |
| `order` | `AB` or `BA` | Session counterbalancing group (`A` = baseline first, `B` = Kinforge first) |
| `setup_seconds` | Non-negative number or empty if missing | Environment setup duration for that tool in the session (recorded separately from `task_seconds`) |
| `task_seconds` | Positive number or empty if missing | Wall-clock task duration from prompt reveal to submission |
| `success` | `true` or `false` | Correctness verdict (see tolerance rule below) |
| `error_kind` | `none`, `pose_mismatch`, `frame_confusion`, `syntax_or_schema`, `namespace_collision`, `tooling_setup`, `abandoned` | Primary failure category (`none` iff `success=true`) |

### Correctness and paired-analysis rules

1. **Accuracy gates success regardless of speed:** mark `success=true` only when (a) any required edited specification passes validation without errors and (b) every reported coordinate component is within **`1e-6` m** (and every reported angle within **`1e-6` rad**, modulo $2\pi$) of the reference table, or names the exact broken endpoint in Task 3. Automated fixture equivalence tests enforce **`1e-9` m**. A fast submission with an incorrect final tool or marker location is marked `success=false` (`error_kind=pose_mismatch` or `frame_confusion`).
2. **Explicit incomplete pairs — never fabricate zeros:** pair records by `(participant_id, task)`. If either the baseline run or the Kinforge run is missing, timed out, or marked `success=false`, classify that pair as `incomplete`. Never substitute `0` seconds for a missing or failed run.
3. **Summary statistics:** report per-tool and per-task median `setup_seconds`, median `task_seconds`, paired time differences (`baseline - kinforge`), error counts by `error_kind`, completed pair count, incomplete pair count, and total `n`. Compute a median percentage reduction in task time **only** across pairs where both runs succeeded (`success=true`) and the baseline `task_seconds` is strictly positive; identical paired timings must yield `0%` median improvement.

## Post-trial debrief and roadmap decision rule

After completing both passes, ask two structured debrief questions:

1. Which step caused the most uncertainty (frame conventions, namespacing, joint state, or syntax)?
2. In your day-to-day work, would you rather author new robot/workcell JSON specifications or inspect, lint, and diff existing native SDF and URDF files in place?

**Follow-up decision (feeds issues #55–#57 / KF-049 to KF-051):**

- If completed pairs show no meaningful reduction in task time or errors for structured JSON authoring, **or** if a majority of participants state that their primary need is reviewing existing SDF/URDF repositories without rewriting them into JSON, prioritize direct native URDF/SDF loading, inspection, semantic diffing, and linting (`KF-049` to `KF-051`, issues #55–#57) ahead of expanding JSON authoring features.
