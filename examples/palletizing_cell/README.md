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

## The demo: a regression caught, located and repaired

`scripts/palletizing-demo.sh` (it needs an installed `kinforge` and `git`, and runs from a checkout because step 5 uses `scripts/model_review.py`) copies this folder
into a directory with a space in its name, runs everything below and asserts every exit
status, number and diagnostic code, not only the output. The excerpts here are its real
output.

**1. The baseline passes.**

```text
$ kinforge test cell.tests.json
PASS — 5 tests, 5 passed, 0 failed, 0 errors, 0 skipped        (exit 0)
```

**2. A one-field edit slides the outfeed 120 mm toward the south arm.** `cell_bad.json` is
`cell.json` with `instances[3].attach.mate.xyz[1]` set to `-0.12`. Nothing else changed, and
the semantic diff says so:

```text
$ kinforge diff cell.json cell_bad.json --units mm              (exit 4: changes found)
Kinforge diff: 1 direct change(s), 16 derived (lengths in mm)
Direct changes:
  ~ instance outfeed  attach/mate/xyz/1: 0 -> -120 mm  [/instances/3/attach/mate/xyz/1]
Derived motion:
  outfeed:
    outfeed/entry moved  geometry (0, -120, 0) mm, 0 rad  <- instance/outfeed/attach/mate/xyz/1
    outfeed/exit moved  geometry (0, -120, 0) mm, 0 rad  <- instance/outfeed/attach/mate/xyz/1
    outfeed/frame moved  geometry (0, -120, 0) mm, 0 rad  <- instance/outfeed/attach/mate/xyz/1
    ...
```

One direct change, and only the outfeed (its frame, its 12 rollers, its three ports) moves:
the arms, the infeed, the pallets and the cartons are untouched, so both gripper tests and the
mass test still pass.

**3. The suite fails exactly the named clearance, and says where.**

```text
$ kinforge test cell_bad.tests.json                              (exit 5)
FAIL — 5 tests, 4 passed, 1 failed, 0 errors, 0 skipped
FAIL cell_bad.tests.json [Outfeed clears the south arm] — measured 0.15, expected 0.2, tolerance 0.0, subject instances outfeed vs arm_b, owners arm_b, outfeed, arm_b/pedestal and outfeed/frame are 0.1500 m apart, 0.0500 m short of 0.2000 m; placements /instances/6 and /instances/3, smallest repair: move outfeed/frame by (0.0, 0.05, 0.0) m (edit /instances/3)
```

The message names the closest pair (the south arm's pedestal and the outfeed's frame), how far
short they are, the two placements to look at (`/instances/6` is `arm_b`, `/instances/3` is the
outfeed that was edited) and the smallest repair: move the outfeed 50 mm back. The same
evidence is in `--json` (`details`) and in the JUnit message.

**4. The repair passes again.** `cell_fixed.json` moves the outfeed back by 55 mm, 5 mm more
than the minimum, so the gap is 0.205 m:

```text
$ kinforge diff cell_bad.json cell_fixed.json --units mm        (exit 4)
Kinforge diff: 1 direct change(s), 16 derived (lengths in mm)
Direct changes:
  ~ instance outfeed  attach/mate/xyz/1: -120 -> -65 mm  [/instances/3/attach/mate/xyz/1]
$ kinforge test cell_fixed.tests.json
PASS — 5 tests, 5 passed, 0 failed, 0 errors, 0 skipped        (exit 0)
```

Every transform of both arms is identical in all three variants (`forward_kinematics` in
`tests/test_palletizing_demo.py`), so the repair did not trade one problem for another.

**5. The pull request summary.** The CI job (`scripts/model_review.py`, #46) turns the same edit
into the Markdown a reviewer sees on a pull request. The demo reproduces it on a scratch git
repository holding the three cells as consecutive commits, and asserts that the summary names the
edited placement and its pointer for both the regression and the repair:

```text
$ python scripts/model_review.py HEAD~2 HEAD~1 review-bad --repo "review repo"      (exit 0)
## Kinforge model review

1 model file(s) changed, 0 failing.

### cell/cell.json (modified, ok)

#### Kinforge diff

1 direct change(s), 16 derived (lengths in m).

##### Direct changes

| Kind | Identity | Op | Field | Before -> after | Pointer |
| --- | --- | --- | --- | --- | --- |
| instance | outfeed | change | attach/mate/xyz/1 | 0 -\> -0.12 m | /instances/3/attach/mate/xyz/1 |

##### Derived motion: outfeed
...
```

The summary is information, not failure: a valid change exits 0 (the failing clearance is the
job of `kinforge test`, step 3).

**6. Pin the parts.** `kinforge lock cell.json` writes `cell.lock.json` with the digests of
the five component files, and `kinforge build cell.json --out cell.sdf --frozen` refuses to
build if any of them changed ([the lock format](../../docs/lock.md)).

What the clearance means: a single configuration, the reference state above. It says nothing
about the arms' motion between picks. Gazebo loading is checked by an optional test in the
smoke job; the SDF is a world with one model per placement, the arms anchored to the world by
a fixed joint so their joints stay movable.
