# Read URDF for analysis

```python
from kinforge.importers import read_urdf

result = read_urdf("robot.urdf")
model = result.model
for warning in result.coverage:
    print(warning.pointer, warning.code, warning.message)
```

`read_urdf(path, *, allow_partial=False)` returns a frozen `UrdfImport`:

| Field | Meaning |
| --- | --- |
| `model` | The validated `CompiledModel` |
| `diagnostics` | Every warning, sorted by pointer |
| `coverage` | The `KF104` warnings: URDF content outside the analysis subset. Today this equals `diagnostics` |
| `source_sha256` | Hex SHA-256 of the bytes that were parsed |

The reader uses pre-expanded URDF files up to 16 MiB. It rejects DTDs,
entities, external XML resources, and unresolved xacro syntax. It reads mesh
filenames as strings, including relative paths and `package://` URIs.

| URDF input | Analysis model |
| --- | --- |
| Link name and inertial mass | Body with the original name, including any slash-qualified segments |
| Complete `<inertial>` (mass, optional origin, `<inertia>` with all six components) | `Body.inertial` (mass, centre-of-mass pose, tensor in the axes of that pose); `Body.mass` takes the same value. A tensor that fails validation (not positive semidefinite, or violating the triangle inequality) is a `KF103` error at the `<inertia>` element |
| `<inertial>` with a mass but no `<inertia>` | Mass only, with a `KF104` warning at the `<inertial>` |
| Visual and collision | First geometry in the first visual and collision, with box, cylinder, sphere, and mesh support |
| Joint origin | Parent-relative XYZ and roll, pitch, yaw. Omitted components behave as identity |
| Revolute and prismatic joints | Joint axis and optional lower and upper position limits, plus the `effort` and `velocity` of `<limit>` when present (read into `JointLimits`, not reported). The default axis is +X |
| Continuous joint | `KF104` error at the joint's `type` attribute. With `allow_partial=True`: a revolute joint with no position limits and a `KF104` warning |
| Fixed joint | Fixed connection |
| Bare leaf link and matching `<link>__fixed` joint | Frame attached to the joint's parent, following Kinforge's exporter convention |
| Floating and planar joints | `KF104` error at the joint's `type` attribute. With `allow_partial=True`: a warning, the connection is omitted and the links are retained |

The reader returns one explicit instance named after the URDF robot. URDF
gives no relative placement between disconnected roots, so a file with
several roots raises `SchemaValidationError` (`KF104`) that lists the sorted
roots. With `allow_partial=True` the instance uses the first root in lexical
order as its reference and reports the missing placements as a warning.
Whole-model forward kinematics requires a connected tree.
Initial joint positions from separate state files are outside this reader's
scope.

Numbers must be plain decimals such as `1`, `-.5` or `1e-3`. Spellings that
Python accepts but XML does not, such as `1_0` or padded values, raise `KF103`.

Link, joint and robot names containing `::`, or with leading or trailing
whitespace, raise `KF204`. A `/` is allowed because Kinforge's own URDF
export qualifies instance members with it (`robot1/base`).

A visual or collision `<origin>` is kept as `Geometry.origin`, except when it is
exactly Kinforge's own placement rule (a cylinder centred `length / 2` along +Z,
everything else at the link origin), which a geometry with no origin already
gets. URDF centres every primitive, so a cylinder with no `<origin>` is stored
with an identity origin rather than the rule. Kinforge's URDF and SDF exports
write the origin back, so a URDF read and exported again places every geometry
where it was.

Warnings use `KF104` with an XML location. They cover extra geometry
and extensions such as `transmission`, `gazebo`, `mimic`,
`safety_controller`, `calibration`, and `dynamics`. A warning on a skipped
element covers its subtree. Warnings describe gaps in the analysis model,
which can affect physical or kinematic behavior. File, XML, field, and model
validation errors raise `SchemaValidationError` with a diagnostic code.

## Partial imports

Content that the analysis subset cannot hold is an error by default, so a clean
result means nothing was changed or left out: a `continuous`, `floating` or
`planar` joint, and several root links. Pass `allow_partial=True` (the
`--allow-partial` flag of `kinforge inspect`) to import anyway; each case is then a
`KF104` warning. Elements and attributes the reader skips (`mimic`, `dynamics`,
`<gazebo>`, `<transmission>` and so on) are always
warnings. `tests/fixtures/urdf/partial_robot.urdf` has one of several of these, and
`tests/test_urdf_import.py` pins its exact coverage report.

## `kinforge inspect robot.urdf`

`kinforge inspect FILE.urdf` reads the file with `read_urdf` and reports it like a
Kinforge document: the robot is one instance named after `<robot name>`, and
`--frame`, `--relative-to`, `--set` and `--format json` work as usual. The joint
state is zero, because a URDF has no initial joint positions. The coverage warnings
go to stderr, so JSON on stdout stays a pure report. The viewer
(`kinforge view robot.urdf`) imports with `allow_partial=True` and still refuses
several roots.
