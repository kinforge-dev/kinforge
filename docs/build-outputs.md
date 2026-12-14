# Reproducible build outputs

The CLI writes files and logs progress to the terminal. Use a regular
filename for `--out`. The special path `-` is unsupported. The suffix
selects SDF or URDF unless `--format` is set. The URDF robot name defaults
to the filename stem, so keep that stem constant when comparing builds.
Each placement with initial positions writes a separate
`<stem>.<instance>.joint_states.json` file. A later build with fewer
placements leaves unrelated and previously generated files alone.

## Comparing builds

From the checkout with Kinforge installed, run the following using Bash.

```bash
work=$(mktemp -d)
for seed in 1 2; do
  for fmt in sdf urdf; do
    PYTHONHASHSEED=$seed python -m kinforge.cli build examples/dual_arm.json \
      --out "$work/$seed/$fmt/cell.$fmt"
    (cd "$work/$seed/$fmt" && sha256sum *) > "$work/$seed-$fmt.sha256"
  done
done
diff -u "$work/1-sdf.sha256" "$work/2-sdf.sha256"
diff -u "$work/1-urdf.sha256" "$work/2-urdf.sha256"
```

Models, bodies, joints and frames are emitted in name order within each
group. Attribute order follows each exporter’s fixed construction order.
The state JSON uses sorted local joint names. Vectors preserve component
order. Python's shortest round-trip float representation preserves precision.
Signed zero becomes positive zero. Omitted XML vectors retain the historical
`0 0 0` spelling. XML and JSON use UTF-8 with no timestamp or build directory.

## Replacement and recovery

The CLI finishes XML serialization and checks well-formedness before
writing. It serializes all state files, rejects output symlinks, directories
and attempts to overwrite the input, then stages bytes and copies of existing
files under a private `.kinforge-*` directory beside the outputs. Direct
Python exporters follow the same procedure for a single XML file.

A successful build replaces existing files. Each rename is atomic on a
filesystem supporting atomic replacement. The CLI installs sidecars first
and XML last. Readers can see a mixture of generations during this sequence.
Use separate output directories for concurrent builds.

If replacement fails, Kinforge restores previously replaced files in reverse
order and removes newly created files. If recovery itself fails, the error
names the retained `old/` directory. Stop other writers, restore the copies
by filename, then rebuild the whole set. After a process or machine crash,
check for leftover staging directories and rebuild before consuming output.
The workflow makes no crash-durability guarantee.

[Fault-injection tests](../tests/test_artifacts.py) cover serialization,
partial writes, failed replacements, rollback and recovery.

## SDF instance placement

One instance is written as a `<model>` directly under `<sdf>`. Several
instances are written as separate models under one `<world>`. A schema 1.1
instance with `"static": true` writes `<static>true</static>` on its model.
The default is `<static>false</static>`.

A static model cannot move at all, which would freeze an articulated one. When
a static placement has a movable joint (a robot on a pedestal), the exporter
writes `<static>false</static>` and a fixed joint `<root>__fixed` from `world` to
the root link instead. The root link keeps its model-frame pose, the other
links are placed exactly as without the flag, and every movable joint stays
movable. A static placement with only fixed joints is a plain static model.
The same rules apply to a single instance written as a bare `<model>`. A
second build of the same input writes identical bytes.

## URDF robots and conversion losses

URDF describes one connected tree and has no world link, so Kinforge never
merges several instances into one file. A model with several instances
requires `kinforge build FILE --out robot.urdf --instance NAME` (diagnostic
KF402 lists the names otherwise; an unknown name is KF412). `render_urdf` and `export_urdf` behave the same way: they accept `instance=` and raise `ExportError` for several instances without one, where they used to write a multi-root forest. A model with one instance, or with no
instances and a single root, needs no selection. Only the selected instance's
`joint_states.json` is written. `--instance` with SDF output is a usage error (exit status 2).

The preflight (`KF402` to `KF411`, see the diagnostic catalog) logs each loss below on stderr. After an instance is selected, `KF402` and `KF404` no longer apply, and every other finding is limited to the selected robot: findings under `/instances/<name>` (placement `KF403`, initial joints `KF405`, the static flag) are reported only for that instance, and findings about bodies, joints and frames only for its members.

| Kinforge | URDF | Loss |
| --- | --- | --- |
| Body key (namespaced, for example `arm2/arm_base`) | `<link name>` | none |
| Joint key, type, parent, child | `<joint name type>` with `<parent>`, `<child>` | none |
| Joint origin | `<origin xyz rpy>` in the parent link frame | none |
| Joint axis | `<axis xyz>` in the joint frame | none |
| Limits lower and upper | `<limit lower upper>` | none; a joint without limits gets no `<limit>` (KF410) |
| Limits effort and velocity (schema 1.1) | `effort` and `velocity` of `<limit>`; SDF `<limit><effort>` and `<velocity>` | none when given. URDF requires both, so one the source lacks is written as the placeholder `1.0` and reported per joint (KF409). SDF writes only what is given |
| Frame | extra `<link>` plus fixed joint `<frame>__fixed` | Not a native frame |
| Body mass with an `inertial` (schema 1.1) | `<inertial><origin><mass><inertia>` | none |
| Body mass without an `inertial` | `<inertial><origin><mass><inertia>` derived from the body's collision (else visual) box, sphere or cylinder at uniform density, centre at the geometry centre (a cylinder at `length / 2` on +Z) | Approximate (KF414). A body with no single primitive geometry gets no `<inertial>` and its mass is dropped |
| Instance placement (pose) | not written | Reported (KF403); place the robot in a launch file |
| Static instance flag | not written | Reported (KF413) for a static instance |
| Initial joint positions | `<stem>.<instance>.joint_states.json` sidecar | Not part of URDF |
| Geometry origin (schema 1.1 `origin`, or read from a URDF) | `<origin xyz rpy>` on visual and collision. Without one, the rule's offset for a cylinder (`0 0 length/2`); boxes, spheres and meshes are centred and get none | none. SDF writes the same placement as `<pose>` |
