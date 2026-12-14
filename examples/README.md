# Kinforge Examples

This directory contains user-facing examples demonstrating how
Kinforge can be used to model robots and environments.

Examples are part of the Kinforge API and are kept stable.

---

## simple_arm.json

A minimal robot arm example.

Demonstrates:
- basic bodies and joints
- simple kinematic chains
- SDF export

Best for learning the schema structure.

---

## external_models.json

An arm beside existing SDF models, schema 1.1.

Demonstrates:
- `external_models`: the same `models/crate.sdf` placed twice with different poses
- a directory model (`model://pallet_rack`, with its `model.config`)
- declared anchors, and what Kinforge reports as not inspected (KF415)

The SDF files are copied by `kinforge example external_models`; Kinforge writes an
`<include>` for each and never rewrites them. See [build outputs](../docs/build-outputs.md#external-sdf-models).

---

## industrial_arm.json

A full industrial arm example using schema v1.

Demonstrates:
- joint limits
- frames (`tool0`)
- default joint states (sidecar file)
- assemblies and instances
- namespacing

Best for realistic robot modeling.

---

## complex_arm.json

A more detailed robot arm with multiple joints and links.

Demonstrates:
- multiple revolute joints
- varied geometry types (cylinders, boxes)
- complex kinematic chains

Best for testing export functionality.

---

## warehouse_world.json

A complete autonomous warehouse scene.

Demonstrates:
- static environment objects (floor, shelves)
- mobile robots as rigid bodies
- multiple instances of the same assembly
- namespacing across object categories
- frames for sensors (e.g. lidar mounts)

This example intentionally avoids controllers or kinematics.
Kinforge models **structure only**.

## [Warehouse world with static scenery](warehouse_world_static.json)

The schema 1.1 variant sets `"static": true` on the floor and both shelves.
Run `kinforge build examples/warehouse_world_static.json --out warehouse.sdf`
to see `<static>true</static>` on those three SDF models. Both carts keep the
default `<static>false</static>`.

## [Dual-arm workcell](dual_arm.json)

Build the version 1.0 example with `kinforge build examples/dual_arm.json --out cell.sdf`.
It reuses the simple arm with a box base, a cylinder and no external meshes.
The two instances expand to four bodies, two shoulder joints and four frames.
Each SDF model has four links and three joints after lowering frames.
Instance `left_arm` uses the explicit namespace `left`. The other placement
uses its instance name `right` as the namespace.

### Reference coordinates

The [moved fixture](../tests/fixtures/dual_arm_moved.json) adds 0.25 m
to the right base along world X. The bases have yaw 0 and π/2 respectively.
Each marker is fixed to its base at local (0.4, 0, 0) m. The right base
rotates this X offset onto world Y. The following translations in metres
hold at both zero and default shoulder positions.

| Target | Reference | Baseline | Moved | Relative yaw |
| --- | --- | --- | --- | --- |
| left/marker | world | (0.4, 0, 0) | (0.4, 0, 0) | 0 |
| right/base | world | (2, 0, 0) | (2.25, 0, 0) | π/2 |
| right/marker | world | (2, 0.4, 0) | (2.25, 0.4, 0) | π/2 |
| right/marker | right/base | (0.4, 0, 0) | (0.4, 0, 0) | 0 |
| right/marker | left/marker | (1.6, 0.4, 0) | (1.85, 0.4, 0) | π/2 |

The articulated `tool0` stays 0.2 m above the shoulder, which sits 0.05 m
above the base. At zero, the right tool faces world Y. At the default
right shoulder angle of −π/2, it faces world X. The left shoulder defaults
to π/2. Both tools stay 0.25 m above their base origins.

The [broken fixture](../tests/fixtures/dual_arm_broken.json) attaches the
marker to an unknown body. Compilation reports KF201 at
`/model/frames/1/attached_to`. See [workcell tests](../tests/test_workcell.py)
for the numerical and export checks.

## [Conveyor cell](conveyor_cell.json)

An infeed (5 m, 13 rollers) and an outfeed (3 m, 0.8 m wide, 7 rollers) of one
parameterized component, [`parts/parametric_conveyor.component.json`](parts/parametric_conveyor.component.json).
The outfeed is placed with `attach` (`infeed/exit` to its own `entry`), so it needs no
pose and follows the infeed's length. The component is a geometry-only model: a frame
box, fixed-joint rollers (cylinders turned so the axis runs across the belt) and the
ports `entry`, `exit` and `surface` (the centre of the transport surface).

| Parameter | Type | Default | Bounds | Meaning |
| --- | --- | --- | --- | --- |
| `length` | length (m) | 5.0 | 0.5 to 30 | frame length along x |
| `width` | length (m) | 0.6 | 0.2 to 3 | frame width; rollers are `width - 0.04` long |
| `height` | length (m) | 0.2 | 0.05 to 2 | frame height |
| `end_margin` | length (m) | 0.1 | 0 to 2 | distance from each end to the nearest roller |
| `roller_radius` | length (m) | 0.04 | 0.01 to 0.2 | roller radius |
| `roller_count` | integer | 13 | 2 to 200 | number of rollers |
| `frame_density` | density (kg/m^3) | 400 | 50 to 8000 | equivalent density of the frame box (a hollow frame is far lighter than solid steel) |
| `roller_density` | density (kg/m^3) | 2000 | 50 to 8000 | density of a roller cylinder |

The pitch is derived, with the closed expression layer: `pitch = (length - 2 * end_margin)
/ (roller_count - 1)`, so 5 m with 0.1 m margins and 13 rollers gives a 4.8 m span and a
0.4 m pitch. A single roller is rejected at the `roller_count` bound, and a pitch below
one roller diameter (`pitch >= 2 * roller_radius`) is a constraint error (`KF218`) that
prints the bound values. The masses follow the geometry: a roller weighs
`roller_density * pi * roller_radius^2 * (width - 0.04)` and the frame `frame_density * length * width * height`,
with box and cylinder inertia tensors derived from the geometry (`"from": "collision"`, 5.63 kg per default roller). See [the design record](../docs/design/components.md#expressions-and-constraints).

**More rollers.** Raising `roller_count` spreads the same span over more gaps: the first and
last rollers stay where they are (the span is still `length - 2 * end_margin`), the pitch
becomes `span / (roller_count - 1)`, the interior rollers move, and the ids are stable:
`roller_0000` to `roller_0012` keep their names and the new roller is `roller_0013` (the
index has a fixed width, so no id is ever renamed). 13 rollers give a 0.4 m pitch, 14 give
0.3692 m, 25 give 0.2 m. `tests/test_conveyor.py` checks it.

**What the placements come to** (`forward_kinematics`, metres; `tests/test_conveyor.py`
checks the same numbers):

| Frame | Position |
| --- | --- |
| `infeed/roller_0000`, `infeed/roller_0012` | x = -2.4 and 2.4 (span 4.8 m), pitch 0.4 m |
| `infeed/surface`, `infeed/exit` | (0, 0, 0.18) and (2.5, 0, 0.18): the centre of the transport surface, 0.18 m above the frame centre (half the 0.2 m frame plus a 0.08 m roller diameter) |
| `outfeed` (root frame) | (4, 0, 0): its centre is half its 3 m length beyond the infeed's exit |
| `outfeed/entry` relative to `infeed/exit` | (0, 0, 0): the ports coincide |
| `outfeed/roller_0000`, `outfeed/roller_0006` | x = 2.6 and 5.4: the outfeed's entry at 2.5 plus its 0.1 m margin, span 2.8 m, pitch 0.4667 m |

`examples/palletizing_cell/` places these two conveyors in a whole workcell, and
[the README picture](https://github.com/kinforge-dev/kinforge/blob/master/docs/assets/palletizing_cell.png)
shows them.
