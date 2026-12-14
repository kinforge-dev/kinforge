# Changelog

All notable changes to Kinforge are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- **Broad-phase benchmark and role selection (#43):** `scripts/bench_broadphase.py` prints candidate and all-pair counts for sparse and dense grids of warehouse carts. `world_bounds` gains `role=` (`any`, `collision`, `visual`) and `kinematics=`. The geometry placement rule is stated in `docs/transforms.md` and the differences from the original plan are recorded in `docs/geometry.md`.

- **`kinforge example` and packaged examples (#54):** `kinforge example` lists the example models and `kinforge example NAME --out DIR` copies one (with the component files it uses) so a plain `pip install` can run `validate` and `inspect` without a clone; `from kinforge import examples` offers `names()`, `read()` and `copy()`. `kinforge/examples/` is kept byte-identical to `examples/` by a test. `scripts/check_docs.py`, run in the `quality` job, resolves links and anchors, rejects unclosed fences and relative README links (PyPI), and runs each `bash runnable` block in an empty directory. CONTRIBUTING gains rule-writing steps and a corrected project map.
- **Local components with typed parameters (#47):** a schema 1.1 document can declare `components` (a pinned `name`, `version` and relative `path`) and place one with `"component": "name@version"` and `parameters`. The component file (`kinforge.component/1`, schema `kinforge/schema/component-v1.json`) declares `length`, `angle`, `integer` and `boolean` parameters with defaults and bounds, a model whose numbers may reference them (`{"param": ..., "scale": ..., "offset": ...}`), one assembly and named ports. Bindings are strictly typed and record their source; each placement gets its own templates, so keys are `<namespace>/<local>`. New diagnostics KF209 to KF216; pointers into a component file read `<path>#<pointer>`. `load_document` reads the files, `parse_object` and `migrate` take `base_dir`, `diff` compares pins, file digests and parameter values, and `impact` attributes their motion. See `docs/design/components.md` and `examples/conveyor_component.json`. `0.1` and `1.0` documents and all goldens are unchanged.
### Fixed

- **Model review no longer fails on features a pull request adds:** a model file that the base branch's tool rejects only because of unknown fields, values or versions, in a pull request that changes the schema or parser, is reported as "Not reviewed" (skipped, not failed). Real errors and failing tests still fail the job, and the summary is also printed in the job log.

- **Anchored articulated placements in SDF (#34):** a schema 1.1 instance with `"static": true` and a movable joint no longer becomes a `<static>true</static>` model, which froze its joints. It is written as `<static>false</static>` with a fixed joint from `world` to its root link (`<root>__fixed`). Placements with only fixed joints are unchanged. Adds a rotation-only and a pedestal fixture, world-level tests, and libsdformat conformance cases for whole worlds and for anchoring.
- **Licence file:** `LICENSE` now holds the full, unmodified Apache License 2.0 text (it previously held only the short notice under the name `License`), so GitHub and package tools recognise the licence. A new `NOTICE` file carries the copyright line (Copyright 2025-2026 Shahwaz Khan and the Kinforge contributors). Wheels and source distributions ship both.

### Added

- **Optional geometry `origin` (schema 1.1):** a visual or collision may carry `origin` with `xyz` and `rpy`, read from a URDF `<origin>` and written back by the URDF and SDF exporters (the world bounds apply it; MJCF refuses it). Documents without it, and every `0.1` and `1.0` document, compile and export byte for byte as before; a URDF cylinder with no `<origin>` is now stored as centred, as URDF defines it. The `1.1` JSON schema gains the field, so its pinned checksum in `tests/test_schema_compatibility.py` changed.


- **Joint effort and velocity limits (#36):** schema 1.1 accepts optional `effort` and `velocity` in a joint's `limits` (numbers >= 0, N·m or N and rad/s or m/s). URDF and SDF write them when given (URDF keeps the `1.0` placeholder, reported as KF409, only for one that is missing), the URDF reader reads `effort` and `velocity` instead of skipping them, and `kinforge diff` compares them. **Changed behaviour:** a URDF exported by Kinforge no longer has coverage warnings, so `kinforge diff` of two unchanged exported URDFs exits 0, not 7, and the reader returns `JointLimits` with the placeholder values as given. `0.1` and `1.0` documents, SDF output and all goldens are unchanged. `kinforge/schema/v1.1.json` changed (new digest); `v0.json` and `v1.json` did not.

- **libsdformat inertial pose conformance (#33):** the conformance test now parses each body's `inertial` through libsdformat and compares the mass, the centre-of-mass pose (also carried to the world frame through the link pose) and the tensor with the authored values at 1e-9, on the schema 1.1 inertial fixtures that have instances (offset and rotated centres of mass, products of inertia). The conformance fixtures are compiled through `kinforge.api`, so they accept schema 1.1.

- **`kinforge diff` for URDF files (#57):** two `.urdf` files (or `--from urdf`) are compared by link and joint name with `kinforge.review.native`; the report lists coverage per side and says "No visible changes" instead of "No changes" when a side was only partly read. New exit status `7`: nothing matched `--fail-on`, but an input had content outside the compared subset (status `4` still means changes were found). New options `--from`, `--allow-partial` and `--out PATH`. Mixed formats are a usage error. Fixtures in `tests/fixtures/native/`.

- **Offline review workflow check and quick start (#29):** `scripts/demo-workflow.sh` runs `init`, `validate`, `inspect`, `diff`, `check`, `lint`, `build` and the broken variants on the packaged demo from a clean install, in a directory whose name contains a space, asserting numbers and codes with `python -I`; `scripts/check-distributions.sh` runs it against the wheel and the sdist. The README quick start is now that sequence (the old one wrote `cell.urdf` from a two-instance model, which has needed `--instance` since #105 and exited 1), tested as written by `tests/test_demo_workflow.py`. `docs/quickstart-timing.md` records a measured run next to the five-minute goal.

- **Overlap and clearance explanations (#45):** `kinforge.analysis.explain_overlaps` reports each pair closer than a required clearance at one named configuration, grouped by owning instances, with template and placement source pointers, the penetration or shortfall, and the smallest translation that restores the clearance. Pairs it skips stay visible as `NotChecked` with a reason, and exclusions require a reason. `DistanceResult` gains `direction`. Library only: the `lint` and `test` commands and the CI step are not part of this change.
- **`kinforge inspect robot.urdf` and strict URDF import (#55):** `kinforge inspect` reads a pre-expanded `.urdf` file through `read_urdf` (coverage warnings on stderr; `--allow-partial` for joints outside the subset). **Changed behaviour:** `read_urdf` now refuses a `continuous`, `floating` or `planar` joint with a `KF104` error unless `allow_partial=True`, as several roots already did; with it they are warnings as before. `kinforge view` passes `allow_partial=True`. New fixture `tests/fixtures/urdf/partial_robot.urdf`.

- **More physical lint rules (#40):** `KFL511` reports a box, sphere or cylinder extent below 1 mm or above 50 m (configurable `min_dimension` and `max_dimension`, measured in metres in the link frame); `KFL512` reports each mesh whose bounds are unavailable instead of skipping it silently; `KFL513` reports a body with mass and no authored `inertial` and is **off by default** (a rule can now set `default_enabled`). `kinforge lint` evaluates 12 rules by default.

- **Pull request model review (#46):** `scripts/model_review.py BASE HEAD OUTDIR` summarizes the model changes between a merge base and a head as `summary.md`, `review.json` and `junit.xml`, reusing `compare`, `analyze` and the report renderers; an advisory read-only `model-review` CI job runs the base branch's copy and writes the job summary. `kinforge.review.report` exports `escape_markdown` and `render_markdown` takes a heading level.

- **`kinforge test` (#42):** runs assertion suites (`*.tests.json`) against the models they reference, compiling each distinct model once, with text or JSON on stdout and `--junit PATH` / `--json PATH` report files (`kinforge/schema/test-report-v1.json`). Suites and tests run in sorted order, so output is byte-stable. `-k PATTERN` selects tests; `--allow-unknown` reports unknown outcomes as skipped; exit statuses: `1` invalid suite or model (wins), `5` an assertion failed, `6` no test collected (`--allow-empty` makes it `0`). `-0.0` is normalized in reports.

- **Narrow-phase distance for named configurations (#44):** `kinforge.analysis.distance` and `pair_distances` compute exact signed clearance between boxes, spheres and cylinders (pure-Python GJK and EPA, no new dependency) under the shared geometry-origin rule. Results are frozen records with `to_json()` and `status` `separated`, `touching`, `penetrating` or `unavailable`. They are explicit about being single-configuration answers. Meshes and scaled primitives are `unavailable`, never a pass.
- **`kinforge view` opens URDF robots:** `kinforge view FILE.urdf [--package NAME=DIR]` reads a pre-expanded URDF with `read_urdf`, loads STL, OBJ and DAE meshes with trimesh (scaled and placed by the geometry origin; paths cannot leave the model or package directories) and falls back to collision geometry, then a marker. `tools/render_media.py --only ur5e` renders the Universal Robots UR5e from the official ROS 2 description at a pinned commit and checksum, never committed. `tests/test_viewer_roundtrip.py` compares link poses of the original and the re-exported UR5e with yourdfpy.
- **URDF reader reads inertials (#31):** a complete `<inertial>` (mass, `<origin>`, `<inertia>`) is read into `Body.inertial` and `Body.mass`; an invalid tensor is a `KF103` error, and an `<inertial>` without `<inertia>` keeps the mass with a `KF104` warning. `<inertial><origin>` and `<inertia>` are no longer reported as unsupported, so Kinforge's own URDF output reads back with its tensors.
- **Inertial export (#31):** a body `inertial` is written by both exporters: SDF `<inertial>` with `<pose>` (centre of mass), `<mass>` and `<inertia>`; URDF `<inertial>` with `<origin>`, `<mass>` and `<inertia>`, tensor in the axes of the centre-of-mass frame. A mass-only body keeps its legacy SDF `<mass>`; in URDF, where urdfdom rejects an `<inertial>` without `<inertia>`, it gets an approximate uniform-density tensor derived from its single primitive collision (else visual) geometry (`kinforge.model.inertia.derive_uniform`; a cylinder's centre is at `length / 2` on +Z), or no `<inertial>` when it has none. New preflight finding `KF414` reports both. **Changed output:** the five URDF goldens (`implicit.urdf`, `simple_arm.urdf`, `industrial_arm.urdf`, `two_arms.arm1.urdf`, `two_arms.arm2.urdf`) no longer contain `<inertial><mass/></inertial>`; every body with a primitive geometry now has an `<origin>` and `<inertia>`, and `implicit.urdf` (no geometry) has none. SDF goldens are unchanged. `KF407` no longer fires for a body that has an `inertial` but no `mass`.
- **3D viewer (`kinforge view`):** `kinforge view FILE` serves an interactive viser scene with a slider per joint, and `--html OUT` writes a self-contained animated page. Needs the optional `kinforge[viewer]` extra; without it the command prints an install hint and exits 2. `kinforge.viewer.scene` builds a renderer-neutral scene (cylinders start at the link origin and extend along +Z; boxes and spheres are centred; meshes are reported as not drawn). `tools/render_media.py` regenerates the README media, and a manually triggered workflow uploads it as an artifact.
- **Schema 1.1 foundation (#6, #31, #34):** `"version": "1.1"` is additive (every 1.0 document stays valid) and adds an optional body `inertial` object (mass, centre-of-mass `pose`, `ixx` to `izz` in kg·m² in the axes of that frame; positive semidefinite with the triangle inequalities) and an optional boolean instance `static`. They lower to `Body.inertial` (`kinforge.model.inertia.Inertial`) and `CompiledInstance.static` (default `False`); versions `0.1` and `1.0` still reject both with `KF103`. Adds `kinforge/schema/v1.1.json` (packaged, with the same compatibility corpus as the runtime), `is_valid_inertia(..., allow_zero=True)` and `migrate(document, "1.1")` (version string only; the default target stays `1.0`). No exporter output changes; the geometry-origin rule is documented in `docs/schema.md` and applied by a follow-up.
- **libsdformat conformance test and advisory CI job (#33):** `tests/conformance/test_sdformat.py` loads generated SDF with `python3-sdformat14` and compares every resolved link, frame and joint pose and axis with `forward_kinematics(mode="zero")` to 1e-9. It skips with a stated reason when the bindings are missing. The `sdformat-conformance` job is not part of the required checks.
- **`kinforge validate` CLI command (#93):** validates and compiles a JSON document without writing output files. `--format json` prints only the `KinforgeError.to_json()` diagnostic array on stdout (`[]` when valid) while keeping logs on stderr.
- **Offline model inspection API (#94):** `kinforge.review.query.inspect_model` and `resolve_name` report instance ownership, joint positions and value sources, source JSON pointers, and world or relative poses (translation, 3×3 rotation matrix, and `Transform.to_rpy()`) with deterministic JSON output (`InspectReport.to_json()`). Ambiguous unqualified local names across multiple instances report `KF207`.
- **Stable CLI exit codes and `--debug` (#93):** `0` for success, `1` for invalid models or export failures, `2` for command-line usage errors, and `3` for unexpected internal errors (printed as a single stderr line unless `--debug` or `KINFORGE_DEBUG=1` is set).
- **Inertia tensors for uniform primitives (#98):** `kinforge.model.inertia` computes centroidal inertia tensors for boxes (`box`), `+Z`-aligned solid cylinders (`solid_cylinder_z`), and solid spheres (`solid_sphere`), shifts tensors via `parallel_axis_shift`, and checks symmetry, positive definiteness, and principal-moment triangle inequalities with `is_valid_inertia`.

### Fixed

- **One geometry-origin rule in SDF and URDF (#33, #40, #43):** boxes, spheres and meshes are centred on the link origin, and a cylinder starts at the link origin and extends along +Z (pose `0 0 length/2`), in both exporters. Behaviour change: boxes on links whose last name segment is `base` are no longer shifted up by half their height in SDF (`kinforge.utils.names.is_base_link` is removed), and URDF visual and collision cylinders now carry an `<origin>` with that offset, so URDF cylinders move up by half their length. `KF408` is retired. Regenerated goldens: `industrial_arm.sdf`, and the four URDF goldens.
- **SDF frame joints no longer contain `::` (#33):** generated fixed joints are named `<frame>__fixed`, as in URDF. libsdformat rejects `::` in element names from SDF 1.8, so earlier SDF output with attached frames could not be loaded. The suffix `__fixed` is now reserved: body, frame and joint names ending in `__fixed` are rejected as `KF204` at load time even when no frame of that name exists, so inputs that were accepted before can now fail (rename the element). Both exporters also fail with `KF204` if a hand-built model would produce a duplicate name.
- **URDF export is one connected tree per instance (#36):** `kinforge build --out robot.urdf` and `render_urdf` now raise `KF402` for a model with several instances unless `--instance NAME` (`instance=` in Python) selects one; they used to write a multi-root forest without the instance placements. An unknown instance is `KF412`. `--instance` with SDF output exits 2.
- **`kinforge completion` subcommand (#93):** splitting CLI dispatch into per-subcommand handlers fixes the `AttributeError` on `kinforge completion --shell bash` and `--shell zsh`, and prints an install hint for `kinforge[completion]` when `argcomplete` is absent.
- **Source distribution test fixtures (#99):** `sdist` archives now bundle `examples/`, `tests/fixtures/`, and `tests/golden/` so `pytest tests` passes from an unpacked source archive, and the release workflow verifies built distributions before publishing.

## [1.1.4] - 2026-12-13

Version bumped in `pyproject.toml` at commit `a53801f` (#81); no `v1.1.4` git tag or PyPI release yet.

### Added

- **Rigid transforms and forward kinematics (#89, #90):** `kinforge.model.pose.Transform` implements right-handed fixed-axis RPY rotation matrices, rigid composition, and inversion, and `kinforge.compiler.kinematics.forward_kinematics` resolves world and relative poses for bodies and attached frames at `"default"` (`1.0` `initial_joints`), `"zero"`, or explicit joint overrides within limits.
- **Asymmetric dual-arm workcell example (#91):** `examples/dual_arm.json` places two differently configured arms in one world.

### Fixed

- **SDF instance isolation and single-namespace qualification (#88):** each `<model>` in an exported SDF world now contains only the links, frames, and joints belonging to its assembly, and member names are prefixed with the instance namespace once (`arm1/arm_base` instead of `arm1/arm2/arm_base`).
- **Upfront identity, assembly, kinematic-graph, and numeric validation (#82, #83, #85, #86, #87):** compilation validates both implicit (instance-free) and explicit models before returning. It now rejects malformed or duplicate names (`KF204`, `KF205`, `KF301`, `KF303`), unknown assemblies (`KF302`), assembly members outside their assembly, invalid declared roots or unreachable bodies (`KF304`–`KF306`), initial joint states outside the selected assembly (`KF206`), rootless cycles, duplicate edges, or multi-parent bodies (`KF307`), non-finite numbers, non-positive geometry dimensions, negative masses, zero-norm joint axes, out-of-bounds `initial_joints`, and SDF export without an explicit instance (`KF401`).
- **Deterministic, atomic build outputs (#92):** XML elements and joint-state JSON keys are emitted in deterministic sorted order (`-0.0` normalized to `0.0`), XML well-formedness is verified before touching destination paths, symlinks/directories/`-`/input overwrites are rejected, and outputs are staged in a sibling temporary directory and replaced atomically with rollback on failure.

## [1.1.3] - 2026-12-13

Version bumped in `pyproject.toml` at commit `09e66af` (#79); no `v1.1.3` git tag or PyPI release.

### Added

- **Structured diagnostics with stable error codes and JSON pointers (#78):** `KinforgeError` subclasses (`SchemaValidationError`, `CompileError`, `ExportError`) carry sorted, immutable `Diagnostic` records (`KF1xx`–`KF4xx`) with RFC 6901 source pointers, related locations, remedies, and `error.to_json()` serialization (`docs/diagnostics.md`).

## [1.1.2] - 2026-12-13

Version bumped in `pyproject.toml` at commit `943ffec` (#76); no `v1.1.2` git tag or PyPI release.

### Changed

- **Python version floor and optional completion extra (#73, #74):** `Requires-Python` is now `>=3.10` (tested on CPython 3.10–3.15), and `argcomplete>=3` moved from core runtime dependencies to the optional `kinforge[completion]` extra.

### Fixed

- **Bundled JSON schemas, license metadata, and README quick start (#73):** built wheels and source distributions now ship `kinforge/schema/v0.json`, `kinforge/schema/v1.json`, and `License` (omitted from the 1.1.1 wheel on PyPI), and the README quick start uses `examples/industrial_arm.json` instead of the missing `examples/kuka_like_arm_v1.json`.

## [1.1.1] - 2025-12-21

Published to PyPI from commit `0958602` with no `v1.1.1` git tag. No `1.0.x` or `1.1.0` versions exist in git history (`pyproject.toml` moved directly from `0.0.1` at tag `v1.0` to `1.1.1`).

### Changed

- **Package version `1.1.1`:** updated `pyproject.toml` version metadata from `0.0.1` to `1.1.1` and removed a tracked `simplebox.sdf` scratch file from the repository root. Compiler and CLI behaviour matched `v1.0` (audited in `docs/baseline-1.1.1.md`).

## [1.0] - 2025-12-21

Tagged `v1.0` in git at commit `82fae94` (`pyproject.toml` still declared `0.0.1`).

### Added

- **Versioned JSON schemas `0.1` and `1.0` (#1, #2):** declarative robot and world models with `bodies` (`box`, `sphere`, `cylinder`, and URI-based `mesh` geometry), `joints` (`revolute`, `prismatic`, and `fixed`), attached `frames`, reusable `assemblies`, world `instances`, and v1.0 per-instance `initial_joints`.
- **SDF and URDF compilation CLI (#1, #2, #3, #4):** `kinforge build INPUT --out OUTPUT [--format {sdf,urdf}]` compiles single-model and multi-instance world specs to SDF 1.8, URDF, and `<stem>.<instance>.joint_states.json` sidecars, using `defusedxml` for safe XML parsing.
- **Examples and core documentation (#1, #2, #3):** `simple_arm.json`, `complex_arm.json`, `industrial_arm.json`, and `warehouse_world.json`, together with `docs/schema.md` and `docs/design.md`.
