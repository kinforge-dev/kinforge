# Two-arm palletizing cell

A complete workcell built only from local components, mating and parametric masses: two
six-axis arms on pedestals with parallel grippers, an infeed and an outfeed roller
conveyor on stands, two pallets and a handful of cartons. It is the example behind the
README's multi-robot picture and the baseline, regression and repair demo.

| File | What it is |
| --- | --- |
| [`cell.json`](cell.json) | The baseline. Reference state below. Passes `cell.tests.json`. |
| [`cell_bad.json`](cell_bad.json) | The regression: **one** field differs, the outfeed's mate offset `attach.mate.xyz[1]` is `-0.12` (the outfeed slid 120 mm toward the south arm). Fails exactly one test. |
| [`cell_fixed.json`](cell_fixed.json) | The repair: the same field is `-0.065` (the failure's smallest repair is 50 mm; 55 mm leaves 5 mm of margin). Passes again. |
| `cell.tests.json`, `cell_bad.tests.json`, `cell_fixed.tests.json` | The same five tests, each naming its own model. |
| [`parts/`](parts) | The five components, below. |

```bash
kinforge test examples/palletizing_cell/cell.tests.json        # exit 0
kinforge test examples/palletizing_cell/cell_bad.tests.json    # exit 5: the clearance fails
kinforge test examples/palletizing_cell/cell_fixed.tests.json  # exit 0
kinforge diff examples/palletizing_cell/cell.json examples/palletizing_cell/cell_bad.json
kinforge build examples/palletizing_cell/cell.json --out cell.sdf
```

## Layout (metres, z up)

The conveyor line runs along x at y = 0 with its transport surface at z = 0.8. The arms
stand either side of it, each with a pallet beyond.

| Placement | Component | Where |
| --- | --- | --- |
| `floor` | (document model) | an 7.2 x 5.8 x 0.04 slab, top at z = 0 |
| `stand_in`, `stand_out` | `conveyor_stand` | x = -2.5 and x = 0.7, rail at z = 0.495 |
| `infeed` | `parametric_conveyor` | mated to `stand_in/top` (4.0 m, 0.6 m wide, 20 rollers) |
| `outfeed` | `parametric_conveyor` | mated entry-to-exit to the infeed (2.4 m, 0.8 m wide, 12 rollers) |
| `arm_a` | `palletizing_arm` | (-0.9, 0.9), north of the line |
| `arm_b` | `palletizing_arm` | (0.7, -0.92), south of the line |
| `pallet_a`, `pallet_b` | `pallet` | one metre beyond each arm's pedestal |
| `box_in_1` to `box_in_4` | `carton` | on the infeed surface (mated to `infeed/surface`) |
| `box_out_1` to `box_out_3` | `carton` | on `pallet_b` (mated to `pallet_b/top`) |

The placements of the line are not typed in: the infeed stands on its stand's `top` port,
the outfeed meets the infeed's `exit`, and every carton rests on the port of what carries it.

## Reference state

`cell.json` fixes the state in `initial_joints`, so every test and picture means the same
configuration:

- **`arm_a`, picking.** Its gripper is open around `box_in_4`, the carton at the end of the
  infeed: the `tcp` frame is at (-0.9, 0, 0.93), the tool points straight down, the palm is
  turned to straddle the carton's 0.3 m width, the fingers are open 0.08 m.
- **`arm_b`, just placed.** Its gripper hovers over the empty slot on `pallet_b` after
  placing the third carton, `tcp` at (0.4, -1.75, 0.62), fingers open.

The joint values were solved with a two-link inverse kinematics for the wrist point and
checked against `forward_kinematics`: both `tcp` frames come out within 1e-4 m of those targets.

## Components (`parts/`)

All primitives, all versioned `1`, all parameterized; masses and inertia tensors follow the
parameters (see [the component design](../../docs/design/components.md)).

| Component | Parameters | Notes |
| --- | --- | --- |
| `palletizing_arm` | `pedestal_height` | pedestal, six revolute joints, a palm with two prismatic fingers, a `tcp` frame; masses with a derived (`from`) tensor |
| `conveyor_stand` | `length`, `width`, `height`, `drop` | a rail on four legs, port `top`; constraint: the legs keep a positive length |
| `parametric_conveyor` | see [`examples/README.md`](../README.md#conveyor-cell) | **a copy** of [`../parts/parametric_conveyor.component.json`](../parts/parametric_conveyor.component.json) |
| `pallet` | `length`, `width` | a deck on three runners (a repeat group), port `top` |
| `carton` | `length`, `width`, `height`, `density` | mass = density x volume (120 kg/m^3 gives 3.6 kg), derived tensor, ports `bottom`, `top` |

**Provenance.** A document may only load component files from its own directory (see
[the component rules](../../docs/design/components.md)), so the conveyor of the
[conveyor example](../conveyor_cell.json) cannot be shared and is copied into `parts/`.
`tests/test_palletizing_demo.py` requires the two files to stay canonically equal. The other
four components were written for this cell; the arm's proportions follow
[`industrial_arm.json`](../industrial_arm.json).

## The tests

| Test | Checks |
| --- | --- |
| Outfeed clears the south arm | `clearance` of `outfeed` against `arm_b` is at least 0.2 m |
| North arm gripper is over the pick box | `arm_a/tcp` is at (-0.9, 0, 0.93) within 1 mm |
| South arm gripper is over the second pallet | `arm_b/tcp` is at (0.4, -1.75, 0.62) within 1 mm |
| Cartons on the infeed weigh 14.4 kg | four cartons of 3.6 kg (mass from density and size) |
| North arm uses its authored joint state | the arm's joints come from `initial_joints` |

In `cell.json` the outfeed's nearest part to `arm_b` is its frame, 0.27 m from the pedestal. In
`cell_bad.json` it is 0.15 m, so the clearance fails and nothing else does: neither arm moved,
so both gripper tests pass. The failure message names the pedestal and the outfeed frame,
the placements to edit (`/instances/6` and `/instances/3`) and the smallest repair
(`move outfeed/frame by (0.0, 0.05, 0.0) m (edit /instances/3)`).
