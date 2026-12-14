# Export reference manifest

Inputs are relative to the project root. Run `kinforge build INPUT --out NAME.EXT`
with no format override. The extension selects the exporter and the stem sets
the URDF robot name. Counts describe the compiled model before lowering.

| Input | Version | Instances / bodies / joints / frames | Roots and markers | Checked outputs in tests/golden |
| --- | --- | --- | --- | --- |
| tests/fixtures/implicit.json | 0.1 | 0 / 1 / 0 / 0 | base, no tool | implicit.urdf |
| examples/simple_arm.json | 0.1 | 1 / 2 / 1 / 1 | arm1/arm_base, arm1/tool0 | simple_arm.sdf, simple_arm.urdf |
| tests/fixtures/two_arms.json | 0.1 | 2 / 4 / 2 / 2 | arm1 and arm2 each own arm_base and tool0 | two_arms.sdf, two_arms.urdf |
| examples/industrial_arm.json | 1.0 | 1 / 7 / 6 / 1 | robot1/base, robot1/tool0 | industrial_arm.sdf, industrial_arm.urdf, industrial_arm.arm1.joint_states.json |
| tests/fixtures/mixed_chain.json | 0.1 | 0 / 4 / 3 / 1 | root, one revolute joint on axis [0, 0, 2], one prismatic joint on axis [4, 0, 0], one fixed joint; used by tests/integration/ros | none |
| examples/warehouse_world.json | 1.0 | 5 / 7 / 2 / 2 | floor, two shelves and two carts with lidar mounts | warehouse_world.sdf |
| tests/fixtures/dual_arm_moved.json | 1.0 | 2 / 4 / 2 / 4 | the baseline with only the `right` placement moved +0.25 m in X | none |
| tests/fixtures/dual_arm_rotated.json | 1.0 | 2 / 4 / 2 / 4 | the baseline with only the `right` placement turned from +pi/2 to +pi about Z, same position | none |
| tests/fixtures/pedestal_arm.json | 1.1 | 2 / 4 / 2 / 4 | the baseline with `left_arm` marked `"static": true`: anchored to the world by a fixed joint, shoulder still movable | none |

SDF can place models in a world. URDF writes a single robot. Both lower tool
frames to fixed joints and links. The industrial arm's nonzero defaults live
in the sidecar keyed by instance name, independent of the XML namespace.
Changing shoulder pitch from 0.7 to 0.25 changes only that JSON value.

## Compatibility notes

- Implicit models have no SDF instance. The CLI rejects them.
- SDF now uses a single namespace and exports only each placement's own
  members (#18). [Ownership tests](../test_ownership.py) check counts and
  endpoints against source assemblies independently of the saved XML.
- URDF describes one robot. A model with several instances needs
  `--instance NAME`, and each golden (`two_arms.arm1.urdf`,
  `two_arms.arm2.urdf`) is one connected tree. Placements are not written
  to URDF (#36).

- URDF writes `<inertial>` with origin, mass and inertia for a body with a
  schema 1.1 `inertial`. For a mass-only body it derives a uniform-density tensor
  from the single primitive collision (else visual) geometry, centred under the
  geometry rule (a cylinder at `length / 2` on +Z), reported as KF414 (#31). A
  body with no such geometry (`implicit.urdf`) gets no `<inertial>`.

## Deliberate updates

Build only the affected case in a temporary directory. For example, from the
repository root, run the following for a reviewed simple-arm SDF change.

```bash
out=$(mktemp -d)
kinforge build examples/simple_arm.json --out "$out/simple_arm.sdf"
diff -u tests/golden/simple_arm.sdf "$out/simple_arm.sdf"
```

After inspecting the difference, explicitly replace the intended file with
`cp "$out/simple_arm.sdf" tests/golden/simple_arm.sdf` and append a final newline
with `printf '\n' >> tests/golden/simple_arm.sdf`. Review sidecars separately.
Explain each changed value and its physical meaning in the PR. Run
`python -m pytest tests/test_golden_sdf.py` and inspect `git diff -- tests/golden`.
Never refresh expected files during tests or CI.

## URDF cross-check

`tests/integration/ros` builds URDF for the industrial arm, `mixed_chain.json` and
each dual-arm instance and compares link placements with Pinocchio (`pin==4.1.0`,
`constraints.txt`) at the zero state, the sidecar defaults and each limit 1e-6
inside, to 1e-9 m and 1e-9 rad. urdfdom's `check_urdf` must accept each file.
The tests carry the `ros` marker, which the default run deselects:
`python -m pytest tests/integration/ros -m ros`. Without the tools they skip
with a reason; `KINFORGE_REQUIRE_ROS=1` fails instead. The advisory `ros-urdf`
CI job installs both tools and is not part of the required checks.
