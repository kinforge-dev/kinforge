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

Input versions 0.1 and 1.0 preserve omitted fields as `None` in the shared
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
