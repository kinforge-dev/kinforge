# Read URDF for analysis

```python
from kinforge.importers import read_urdf

model, warnings = read_urdf("robot.urdf")
for warning in warnings:
    print(warning.pointer, warning.code, warning.message)
```

The reader uses pre-expanded URDF files up to 16 MiB. It rejects DTDs,
entities, external XML resources, and unresolved xacro syntax. It reads mesh
filenames as strings, including relative paths and `package://` URIs.

| URDF input | Analysis model |
| --- | --- |
| Link name and inertial mass | Body with the original name, including any slash-qualified segments |
| Visual and collision | First geometry in the first visual and collision, with box, cylinder, sphere, and mesh support |
| Joint origin | Parent-relative XYZ and roll, pitch, yaw. Omitted components behave as identity |
| Revolute and prismatic joints | Joint axis and optional lower and upper position limits. The default axis is +X |
| Continuous joint | Revolute joint with no position limits |
| Fixed joint | Fixed connection |
| Bare leaf link and matching `<link>__fixed` joint | Frame attached to the joint's parent, following Kinforge's exporter convention |
| Floating and planar joints | Warning. The connection is omitted and the links are retained |

The reader returns one explicit instance named after the URDF robot. If the
file contains several disconnected roots, the instance uses the first root
in lexical order as its reference and reports the missing relative
placements. Whole-model forward kinematics requires a connected tree.
Initial joint positions from separate state files are outside this reader's
scope.

Warnings use `KF104` with an XML location. They cover extra geometry,
inertial and geometry origins, inertia tensors, effort and velocity limits,
and extensions such as `transmission`, `gazebo`, `mimic`,
`safety_controller`, `calibration`, and `dynamics`. A warning on a skipped
element covers its subtree. Warnings describe gaps in the analysis model,
which can affect physical or kinematic behavior. File, XML, field, and model
validation errors raise `SchemaValidationError` with a diagnostic code.
