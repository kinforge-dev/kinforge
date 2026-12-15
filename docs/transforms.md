# Pose and transform conventions

Kinforge uses right-handed Cartesian axes, metres for lengths and radians
for angles. Positive rotation follows the right-hand rule around the named
axis. Vectors are columns. An active transform from local frame B into its
parent A acts on points as `p_A = R_AB @ p_B + t_AB`. A direction uses
only `R_AB @ d_B`.

A placement maps the root into world coordinates. A joint origin maps
the zero-position joint frame into the parent body. A frame pose maps
the frame into its attached body. Translation is expressed in parent axes.
The three RPY angles apply roll around fixed X, then pitch around fixed Y,
then yaw around fixed Z.

```text
R = Rz(yaw) @ Ry(pitch) @ Rx(roll)
R_AC = R_AB @ R_BC
t_AC = R_AB @ t_BC + t_AB
R_BA = transpose(R_AB)
t_BA = -R_BA @ t_AB
```

Input versions 0.1, 1.0 and 1.1 preserve omitted fields as `None` in the shared
`Pose`. For calculations, an omitted translation means zero and omitted
angles mean identity rotation. An absent pose is the identity transform.
XML formatting remains separate from these calculations.

```python
from math import pi
from kinforge.model.pose import Pose, Transform

base = Transform.from_pose(Pose(xyz=(2, 0, 0), rpy=(0, 0, pi / 2)))
tool = Transform.from_pose(Pose(xyz=(0.4, 0, 0)))
world_tool = base.compose(tool)
```

Here the local X offset points along world Y. The tool origin is
`(2, 0.4, 0)` and its X direction is `(0, 1, 0)`. Reversing composition
would put the origin at `(2.4, 0, 0)`.

[Transform tests](../tests/test_transforms.py) check inverse products to
an absolute tolerance of `1e-10` metres per translation component and
`1e-10` per rotation matrix entry. The latter bounds the angular error
below `1e-9` radians for proper rotations. Matrices remain well-defined at
pitch ±π/2, where Euler angles can be ambiguous.

## Geometry placement in the link frame

Geometry is placed relative to its link by one rule, whatever the target. A
box, sphere or mesh is centred on the link origin. A cylinder starts at the
link origin and extends along the link's +Z axis, so a cylinder of length `L`
has its centre at `(0, 0, L / 2)` in the link frame. There is no offset that
depends on a link's name or on the target format; `kinforge.model.body.geometry_origin`
is the single definition. SDF, URDF and the world bounds use it, the narrow-phase
distance places geometry by the same rule, and the bounds report records the convention name
`link-centered-box-sphere-positive-z-cylinder`. When a geometry carries its own `origin` (schema 1.1, or read from a URDF),
that origin replaces this default rule, and the URDF reader and both exporters
preserve it. This is the owner decision recorded on
[#43](https://github.com/kinforge-dev/kinforge/issues/43), with the exporter work
in [#33](https://github.com/kinforge-dev/kinforge/issues/33); see
[geometry.md](geometry.md) for the bounds built on it.

## Forward kinematics

```python
from kinforge.compiler.kinematics import forward_kinematics

result = forward_kinematics(model, overrides={"arm1/shoulder": 0.0})
tool_in_base = result.relative("arm1/tool0", "arm1/arm_base")
world_tool = result.world["arm1/tool0"]
```

For each movable joint, a qualified override wins, including an explicit
zero. Otherwise `mode="default"` resolves version 1.0 and 1.1 local initial values
through the owning instance. Version 0.1 and unassigned joints fall back
to zero. `mode="zero"` skips all defaults and still accepts overrides.
Zero is a geometric reference even when outside the travel range.
Supplied positions must be finite and within the joint limits. Unknown
keys, attempts to move fixed joints and missing frame queries raise
`ValueError`. Use the flattened key for implicit models.

Results include `version`, `mode`, and read-only `positions` and `sources`
maps. The latter records `zero`, `initial_joints` or `override` for each
movable joint. Fixed joints contribute their origin only.

The root starts at the instance pose or identity. Each child receives
`parent.compose(origin).compose(motion)`. Motions use a unit axis in
the joint frame. Prismatic values are metres and revolute values are
radians. Attached frames follow their body once. A relative query applies
the inverse of the reference world transform to the target world transform.

In the [mixed chain test](../tests/test_kinematics.py), a positive quarter
turn about Z rotates the rail's 1 m X offset and 0.2 m extension onto world
Y. The fixed end adds 0.3 m along Z. The expected world transform is

```text
[ 0 -1  0  0   ]
[ 1  0  0  1.2 ]
[ 0  0  1  0.3 ]
[ 0  0  0  1   ]
```

## Mating placements by named ports

A schema `1.1` placement may carry `attach` instead of `pose`:

```json
{ "name": "belt_b", "component": "conveyor@1",
  "attach": { "parent": "belt_a/out", "port": "in",
              "mate": { "xyz": [0, 0, 0.01], "rpy": [0, 0, 0] } } }
```

`parent` is `<instance>/<name>`; the name is a component port or, failing that, a
frame (or body) of the parent's members. `port` is the same kind of name on the
placement itself. `mate` is the pose of the child port in the parent port's basis
and defaults to identity. The child's root pose is

```
T_world_child = T_world_parentport @ T_mate @ inverse(T_child_port)
T_world_parentport = T_world_parent @ T_parent_port
```

where each `T_x_port` comes from one forward-kinematics pass and does not depend on
any instance pose. The result is stored as the child's `CompiledInstance.pose`
(rounded to 1e-12 m and rad, so output has no `-0.0` or `1e-17` noise) and
`attached_to` names the parent port. Instances resolve in dependency order, an
unknown parent or port is `KF310`, a cycle is `KF311`, and `attach` with `pose` or
with `repeat` is `KF309`. `parent` may name a copy made by `repeat` (`r_0001/out`).

**Static only.** The mate is evaluated once, at the initial joint state, and the
child does not follow later motion of the parent. If the parent port lies below a
movable joint, the child stays where it was mated; an articulated attachment needs one
merged instance or a joint between models, which neither exporter emits.
`kinforge diff` compares `attach/parent`, `attach/port` and `attach/mate`, and
`impact` lists a mated child under the cause that moved its parent port.

## Comparison tolerances

`kinforge.review.diff.compare()` reports a change when two authored values
differ by more than an absolute threshold. The defaults of the frozen
`Tolerance` record are:

| Field | Default | Applies to |
| --- | --- | --- |
| `length` | `1e-9` m | pose translations, box sizes, radius, length, prismatic limits and initial values |
| `angle` | `1e-9` rad | the angle of the relative rotation between two RPY poses, revolute limits and initial values |
| `mass` | `1e-9` kg | body mass |

Orientations are compared through `Transform.from_pose()`. The angle of
`R_a^T @ R_b` is the distance, so yaw `0` and `2π` are equal. Omitted `xyz`
and `rpy` count as zero. Joint axes, mesh scale, names, types, endpoints,
`attached_to` and mesh URIs are compared exactly, and a missing mass is not
treated as any default. See [the review package layout](review-package.md).
