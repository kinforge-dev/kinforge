# Kinforge JSON Schema

This document describes the Kinforge JSON schema used to define
robot and world models in a structured, versioned, and compiler-friendly way.

Kinforge schemas are **declarative**:
they describe *what exists*, not *how a simulator should load it*.

---

## Schema Versioning

Kinforge uses explicit schema versions.

| Version | Description |
|------|------------|
| `0.1` | Structural robot models (bodies, joints, frames, assemblies) |
| `1.0` | Adds default joint states (`initial_joints`) |
| `1.1` | Adds optional body `inertial`, geometry `origin`, instance `static` and local components with typed parameters; every `1.0` document stays valid |

Schemas are **backward compatible** within a major version.
Breaking changes require a new major version.

See [Schema migration](migration.md) for upgrading a document from the command line or Python.

---

## Schema and runtime compatibility

The Draft 7 files describe editor validation. The runtime models and compiler
decide whether Kinforge can build a document. Choose by the literal version
string before validating its contents. An unknown or missing version produces
KF102 with no fallback.

| Document | Editor schema | Runtime |
| --- | --- | --- |
| `0.1` | [v0.json](../kinforge/schema/v0.json) | [DocumentV0](../kinforge/parser/models_v0.py) |
| `1.0` | [v1.json](../kinforge/schema/v1.json) with relative references to v0 | [DocumentV1](../kinforge/parser/models_v1.py), then [v0 validation during compilation](../kinforge/compiler/compiler_v1.py) |
| `1.1` | [v1.1.json](../kinforge/schema/v1.1.json) with relative references to v0 and v1 | [DocumentV11](../kinforge/parser/models_v1_1.py), compiled by the same function as `1.0` |

The [shared corpus](../tests/test_schema_compatibility.py) records the
following legacy behavior. The body rows apply to both versions.

| Input | Draft 7 | Runtime |
| --- | --- | --- |
| `"mass": 1` or a box with three dimensions | Accept | Accept |
| Typo `"mas": 1` | Accept | Reject at `/model/bodies/0/mas` |
| Box without size | Accept | Reject at `/model/bodies/0/visual` with the missing size requirement |
| Two box dimensions or negative mass | Reject | Reject |
| `"mass": "1"` or `"mass": null` | Reject | Coerce to 1.0 or treat as omitted |
| `initial_joints` on a 0.1 instance | Accept as extra property | Reject |
| 1.0 default for a declared joint, number / numeric string / null | Accept / reject / reject | Accept / coerce / reject |
| 1.0 default for an unknown joint | Accept numeric value | Reject the reference with KF203 |

The `1.1` rows of the same corpus:

| Input | Draft 7 | Runtime |
| --- | --- | --- |
| `inertial` with `mass`, `ixx`, `iyy`, `izz` (and optional `ixy`, `ixz`, `iyz`, `pose`) | Accept | Accept |
| A principal moment of exactly 0 (thin rod) | Accept | Accept |
| Missing `izz`, `mass` of 0, or a negative `ixx` | Reject | Reject |
| `inertial` violating the triangle inequality, or a tensor that is not positive semidefinite | Accept (Draft 7 cannot express it) | Reject with KF103 at `/model/bodies/0/inertial` |
| `inertial.mass` different from the body's `mass` | Accept (two fields) | Reject with KF103 at `/model/bodies/0/inertial/mass` |
| `inertial` on a `0.1` or `1.0` body, a geometry `origin` on a `0.1` or `1.0` document, or `static` on a `0.1` or `1.0` instance | Accept as extra property | Reject with KF103 |
| Geometry `origin` with `xyz` and `rpy` on a `1.1` visual or collision | Accept | Accept; a wrong length or an unknown key is KF103 at `/model/bodies/N/visual/origin/...` |
| `"static": true` / `"true"` / `1` | Accept / reject / reject | Accept / reject / reject (strict boolean) |

A schema cannot verify that joint names exist in the model. This semantic
check remains separate from the structure of the state map.

### Reproduce offline

With the test extra installed, run `python -m pytest tests/test_schema_compatibility.py`.
It reads resources with `importlib.resources`, verifies SHA-256 digests from
[0958602](https://github.com/kinforge-dev/kinforge/commit/095860279b4ce743fe00090adbd4eb5c2a3b8a00)
and registers both schema IDs without a network retriever. The original
PyPI 1.1.1 wheel omitted those files. The [archive check](../scripts/check-distributions.sh)
repeats this corpus outside the checkout against each installed distribution
after checking base dependencies. Installation requires package index access.

### Proposed future strict format

Keep the released schema bytes unchanged. A future `2.0` could close object
properties, require geometry-specific fields and reject coercion and explicit
nulls consistently. This version is a proposal. Continue to use a supported
version today. For documents that work across validators, replace
`"mas": "5"` with `"mass": 5`, omit optional nulls, and give a box explicit
dimensions such as `{"type": "box", "size": [0.3, 0.3, 0.1]}`. For joint
defaults, use `"version": "1.0"` with numbers keyed by declared joint names.

## Top-Level Structure

```json
{
  "version": "1.0",
  "model": { ... },
  "assemblies": [ ... ],
  "instances": [ ... ]
}
```
# Top-Level Fields

| Field        | Required | Description                        |
| ------------ | -------- | ---------------------------------- |
| `version`    | yes      | Schema version                     |
| `model`      | yes      | Robot model definition             |
| `assemblies` | no       | Logical groupings of model parts   |
| `instances`  | no       | Concrete instantiations in a world |


# Model

The `model` section defines the template for a robot model.

```json
"model": {
  "bodies": [ ... ],
  "joints": [ ... ],
  "frames": [ ... ]
}
```

# Bodies

Bodies represent rigid links in the robot.

```json
{
  "name": "upper_arm",
  "mass": 18.0,
  "visual": { ... },
  "collision": { ... }
}
```

# Body Fields

| Field       | Description        |
| ----------- | ------------------ |
| `name`      | Unique identifier  |
| `mass`      | Mass in kilograms  |
| `visual`    | Visual geometry    |
| `collision` | Collision geometry |


# Geometry Types

Supported geometry types:

- `box`
- `sphere`
- `cylinder`
- `mesh` (URI based)

Units are meters, kilograms, radians.

# Joints

Joints define the kinematic relationships between bodies.

```json
{
  "name": "joint_2_shoulder_pitch",
  "type": "revolute",
  "parent": "shoulder",
  "child": "upper_arm",
  "origin": { "xyz": [0,0,0.35], "rpy": [0,0,0] },
  "axis": [0,1,0],
  "limits": { "lower": -2.0, "upper": 2.0 }
}
```

# Joint Fields
| Field    | Description                    |
| -------- | ------------------------------ |
| `parent` | Parent body name               |
| `child`  | Child body name                |
| `origin` | Joint frame relative to parent |
| `axis`   | Rotation / translation axis    |
| `limits` | Optional joint limits          |


# Frames

Frames represents **named reference frames** attached to bodies

```json
{
  "name": "tool0",
  "attached_to": "wrist_2",
  "pose": { "xyz": [0,0,0.1], "rpy": [0,0,0] }
}
```

Frames:
- do not affect kinematics
- are exported as fixed links in SDF/URDF
- are used for tools, sensors, mounts


# Assemblies

Assemblies group bodies and joints logically.

```json
{
  "name": "industrial_arm",
  "root": "base",
  "bodies": [ ... ],
  "joints": [ ... ]
}
```

Assemblies:
- are not physical entities
- exists only during compilation
- enable resume and instancing


# Instances

Instances places assemblies in a world.

```json
{
  "name": "arm1",
  "assembly": "industrial_arm",
  "namespace": "robot1",
  "pose": {
    "xyz": [0.0, 0.0, 0.0],
    "rpy": [0.0, 0.0, 0.0]
  },
  "initial_joints": {
    "joint_2_shoulder_pitch": 0.7,
    "joint_3_elbow_pitch": -1.0,
    "joint_4_wrist_pitch": 0.4
  }
}
```

# Instance Fields
| Field            | Description                |
| ---------------- | -------------------------- |
| `name`           | Unique instance identifier |
| `assembly`       | Referenced assembly name   |
| `namespace`      | Prefix for generated names |
| `pose`           | World pose                 |
| `initial_joints` | Default joint angles (v1)  |


# Default Joint States

`initial_joints` specifies **runtime joint positions**

```json
"initial_joints": {
  "joint_2_shoulder_pitch": 0.7,
  "joint_3_elbow_pitch": -1.0
}
```

These values:
- are not **embedded** in SDF/URDF
- are emitted as a **sidecar JSONfile**
- can be applied by controllers or simulators

# Coordinate Conventions

- **Units**: meters, radian, kilograms
- Right-handed coordinate system
- Cylinders extends along +Z axis
- Joint frames are at the parent-child interface

## Identity rules

Template names are case sensitive. Bodies and frames share a name scope
because both become links. Joints and assemblies each have their own scope.
Each assembly can list a given body or joint once. Reuse the same assembly
by declaring placements with distinct names.

Local names cannot be empty, start or end with whitespace, or contain
`/` or `::`. A namespace can contain slash-separated local names such as
`robots/cart_1`. Omitted, null and empty namespaces retain the existing
fallback to the instance name. Two placements cannot produce the same
qualified body or joint name. These checks run before expansion and apply
to both versions even if a legacy editor schema accepts the document.

For example, placing `simple_arm` twice with instance names `arm1` and
`arm2` and no explicit namespace produces distinct roots `arm1/arm_base`
and `arm2/arm_base`. Giving the second placement namespace `arm1` produces
[KF303](diagnostics.md) at `/instances/1/namespace` with a related pointer
to `/instances/0/name`.

## Assembly scope

Compilation checks every declared assembly, including unused ones, before
expanding instances. Each selected joint must connect two bodies in that
assembly. The declared root must belong to it, have no incoming joint and
reach all of its bodies by following parent-to-child edges. A reference
elsewhere in the document cannot satisfy a missing local member.

Each placement keeps its own root. Reusing an assembly or composing multiple
assemblies does not impose one root across the world. With no placements,
Kinforge still validates declared assemblies and compiles the implicit
model without adding a namespace or instance. The SDF exporter requires an
explicit instance.

## Numeric rules for the legacy profile

The runtime applies this profile to both `0.1` and `1.0`. The released JSON
schemas are unchanged. All supplied numbers must be finite, including pose
components, scales, bounds and initial values.

- Box dimensions, radii and cylinder lengths must be positive. Mesh scales
  retain their signs.
- Use positive mass in kilograms for dynamic bodies. Both versions allow
  zero for compatibility with static models. Zero does not set a simulator
  static flag. With mass omitted, SDF uses 1 kg and URDF omits the inertial
  element. A mass without an `inertial` (every `0.1` and `1.0` document) is
  written to SDF as `<mass>` alone. URDF needs a tensor with the mass (urdfdom
  rejects an `<inertial>` without `<inertia>`), so the exporter derives a
  uniform-density one from the body's single primitive geometry, and writes no
  `<inertial>` when there is none; the preflight reports both as KF414.
- Revolute and prismatic joints require an axis. Fixed joints can omit it.
  Every supplied axis must have a finite Euclidean norm greater than
  `1e-12`. Kinforge preserves the supplied components without normalizing
  them. Supply a unit vector for targets that require one.
- Limits are inclusive. Equal limits lock the position. An omitted bound
  leaves that side unconstrained, while zero is a real bound.
- Version `1.0` initial positions use local movable joint names from the
  selected assembly. Positions must respect both supplied bounds. Omission
  leaves the position unspecified. Fixed joints have no position to set.


## Version 1.1

Version `1.1` is additive. Every `1.0` document becomes a valid `1.1` document
by changing only `"version"`, and `kinforge.migrate.migrate(document, "1.1")`
does exactly that. Versions `0.1` and `1.0` keep rejecting the new fields with
KF103.

### Body `inertial`

A solid cylinder of radius 0.04 m and length 0.4 m. Under the
[geometry origin rule](#geometry-origin-rule) it starts at the link origin and
extends along +Z, so its centre of mass is at `z = length / 2 = 0.2`:

```json
{
  "name": "arm_link",
  "collision": { "type": "cylinder", "radius": 0.04, "length": 0.4 },
  "inertial": {
    "mass": 2.0,
    "pose": { "xyz": [0, 0, 0.2], "rpy": [0, 0, 0] },
    "ixx": 0.0274667, "iyy": 0.0274667, "izz": 0.0016
  }
}
```

The moments are those of a uniform solid cylinder: `izz = m r² / 2 = 0.0016` and
`ixx = iyy = m (3 r² + L²) / 12 ≈ 0.0274667` kg·m².

- `mass` is in kilograms and must be greater than 0.
- `pose` is the centre-of-mass frame relative to the body frame (omitted
  `xyz` and `rpy` are zero, as for every pose).
- `ixx`, `iyy`, `izz` and the products `ixy`, `ixz`, `iyz` (default 0) are in
  kg·m² about the centre of mass, **expressed in the axes of the `pose` frame**
  (as in URDF `<inertial><origin>`). `ixx`, `iyy` and `izz` are required
  unless `from` is given.
- `from` (`"collision"` or `"visual"`) asks for the tensor of a uniform solid
  with that geometry's shape and the body's `mass`, instead of writing it. The
  centre of mass and its axes are the geometry's placement in the body (its
  `origin` when it has one, otherwise the geometry rule), so a rotated box gets
  its moments about its own axes and `pose` carries the rotation. A tensor
  written out always wins: `from` next to `ixx`, `iyy` and `izz` has no effect.
  `pose` and the products of inertia without a tensor are refused. A mesh, a
  scaled primitive, a missing geometry or missing dimensions is KF312 at
  `/model/bodies/N/inertial/from`; an unknown value fails the schema. Nothing is
  derived unless `from` is written, and a derived tensor follows the geometry: editing
  the size or `origin` changes it, so review the geometry change and the tensor together; a body with only `mass` keeps its old
  behaviour (see below).
- The tensor must be finite, symmetric and positive semidefinite, and its
  principal moments must satisfy the triangle inequalities. A moment of exactly
  zero (a thin rod, a point mass) is accepted. `kinforge.model.inertia.is_valid_inertia`
  keeps its stricter default (positive definite); `inertial` uses its
  `allow_zero=True` mode.
- A body may also give `mass`. If both are present they must be equal, otherwise
  KF103 at `/model/bodies/N/inertial/mass`. `Body.mass` stays as authored and is
  never filled in from `inertial`.
- In the compiled model, `Body.inertial` is a frozen
  `kinforge.model.inertia.Inertial(mass, ixx, iyy, izz, ixy, ixz, iyz, com, source)` with
  `tensor()`, `tensor_in_body_axes()` (the tensor turned by `com.rpy`, `R I Rᵀ`,
  via `rotate_inertia`) and `validate()`. Every instantiated copy of the body
  gets it. `source` is `"authored"` for written numbers and for a URDF file the
  reader parsed, and `"computed:collision"` or `"computed:visual"` for a
  derived tensor. A body whose inertia is unknown has no `Inertial` at all, so
  unknown stays different from a zero tensor.
- Frame links. A `frames` entry is written as a link plus a fixed joint. In SDF
  that link carries a fixed 0.001 kg mass (`DEFAULT_FRAME_MASS`) and no tensor,
  so libsdformat accepts it as a massless-in-effect marker; the number is a
  writer default, not authored data, it never appears on a `Body`, and a frame
  can not carry an `inertial`. In URDF a frame is a link with no `<inertial>`
  at all.

### Geometry `origin`

A `1.1` `visual` or `collision` may carry an optional `origin` with `xyz` (metres)
and `rpy` (radians), the same shape as a frame `pose`. It says where the geometry
sits in its body's frame, as a URDF `<origin>` does. Omitted parts are zero.

```json
{ "name": "forearm", "visual": { "type": "mesh", "uri": "forearm.dae",
  "origin": { "xyz": [0, 0, 0.138], "rpy": [1.5707963267948966, 0, 0] } } }
```

Without an `origin` the [geometry rule](#geometry-origin-rule) places the
geometry, so every document that has none compiles and exports exactly as before.
With one, the origin replaces the rule: it is not added to it. In the compiled
model it is `Geometry.origin`, a `kinforge.model.pose.Pose`; every instantiated
copy of the body gets it. SDF writes it as the visual or collision `<pose>` and
URDF as `<origin>`; the world bounds apply it. MJCF cannot place a geometry, so
that exporter refuses a body whose geometry has one. `0.1` and `1.0` documents
reject the field with KF103.

### Joint limits `effort` and `velocity`

```json
{ "name": "shoulder", "type": "revolute", "parent": "base", "child": "arm_link",
  "axis": [0, 0, 1],
  "limits": { "lower": -3.14, "upper": 3.14, "effort": 30.0, "velocity": 2.0 } }
```

- `effort` is in N·m for a revolute joint and N for a prismatic one; `velocity`
  is in rad/s or m/s. Both are optional, finite numbers greater than or equal to
  zero (a string or boolean is rejected with `KF103` at
  `/model/joints/N/limits/effort`).
- Both are lowered onto `JointLimits.effort` and `.velocity` of every instance of
  the joint. `0.1` and `1.0` still reject them with `KF103`.
- URDF writes them in `<limit>`, SDF in `<axis><limit>`. URDF requires both, so
  one that is missing is written as the placeholder `1.0` and reported as `KF409`;
  SDF writes only what is given. The URDF reader reads them back, so a file
  that Kinforge exported has no coverage gap. `kinforge diff` compares them
  (`limits/effort`, `limits/velocity`, in `N*m` or `N` and `rad/s` or `m/s`).

### Instance `static`

`"static": true` marks an instance that never moves in simulation. It must be a
boolean (`"true"` and `1` are rejected). The default is `false`, and it lowers
to `CompiledInstance.static`.

### Geometry origin rule

One rule applies to every exporter: a **cylinder starts at the link origin and
extends along +Z** (from `z = 0` to `z = length`), and **boxes and spheres are
centred** on the link origin. No geometry is shifted by the name of its link.

Both exporters and the world bounds apply this rule
(`kinforge.model.body.geometry_origin`). SDF writes the offset of a cylinder as a
visual and collision pose, and URDF as an `<origin>`; boxes, spheres and meshes
get none. The old SDF shift of boxes on links named `base` is gone.
A body `inertial` is exported: SDF gets `<inertial><pose>`, `<mass>` and `<inertia>`
with the six tensor components, URDF gets `<origin>`, `<mass>` and `<inertia>`, both
in the axes of the centre-of-mass `pose` and with the body frame as default. A body
without an `inertial` exports as before in SDF. In URDF it gets an approximate
uniform-density `<inertial>` derived from its single primitive geometry, or none
when it has no such geometry (see KF414).

### Components

A `1.1` document can place a reusable, versioned, parameterized template that lives
in its own local JSON file instead of an assembly of its own `model`:

```json
{
  "version": "1.1",
  "components": [{ "name": "conveyor", "version": "1", "path": "parts/conveyor.component.json" }],
  "model": { "bodies": [] },
  "instances": [
    { "name": "belt_a", "component": "conveyor@1", "parameters": { "length": 5.0, "rollers": 12 } }
  ]
}
```

`components` pins each file by name and version; a placement uses `component`
(`name@version`) instead of `assembly`, never both, and `parameters` holds only design
values. `initial_joints` stays placement state and names joints local to the
component. Paths are relative to the document and cannot leave its directory. The
component file (`format` `kinforge.component/1`, schema
[component-v1.json](../kinforge/schema/component-v1.json)) declares typed parameters
(`length` in m, `angle` in rad, `integer`, `boolean`, each with an optional default
and inclusive bounds), a `model`, one `assembly` and named `ports`. Numbers in the
model may be `{"param": name, "scale": s, "offset": o}`, replaced by `value * s + o`
and checked against the kind of the position (length or angle). Binding precedence is
a placement's value, then the declared default, then an error; every binding records
its source and pointer. Values are strictly typed: `true` is never a number and `5.0`
is not an integer. Compiled instances carry `component` and `parameters`, and members
are named `<namespace>/<local>` as for assemblies. See
[the design record](design/components.md) and diagnostics KF209 to KF216.
`kinforge.migrate.migrate` takes `base_dir` for documents that declare components.

#### Repeats

A component file may hold `repeats` (members repeated `count` times, with `{i}` in
their names and a `spacing`), and a `1.1` placement may carry
`"repeat": {"count": n, "spacing": [dx, dy, dz]}`, which expands to `<name>_0000`,
`<name>_0001`, ... Counts run from 1 to 1024 and the document generates at most
100000 bodies (KF308). The rules, the offset of generated joints and frames and the
provenance fields are in [the design record](design/components.md#repeats).

Numbers in a component's model may also be expressions (`add`, `sub`, `mul`, `div`,
`neg` over parameters and numbers, typed by kind and capped in depth and size), and a
component may list `constraints` that the bound values must satisfy (`KF217` for an
expression that divides by zero or is not finite, `KF218` for a violated constraint).
See [Expressions and constraints](design/components.md#expressions-and-constraints) and
the parameterized conveyor in [`examples/`](../examples/README.md#conveyor-cell).

A component's `mass` and `inertial` fields take the same expressions (parameter types
`mass` in kg and `density` in kg/m^3), so a roller's mass and tensor can follow its radius
and length; see [Parametric mass and inertia](design/components.md#parametric-mass-and-inertia).

### External SDF models

`external_models` places an existing SDF model without importing it. The model stays a
file Kinforge never rewrites; the build writes an `<include>` for it.

```json
"external_models": [
  { "name": "crate_left",  "uri": "models/crate.sdf", "pose": { "xyz": [1.5, -0.6, 0] }, "anchors": ["top"] },
  { "name": "rack", "uri": "model://pallet_rack", "pose": { "xyz": [3, 0, 0] } }
]
```

- `name` is the placement's name in the world. It follows the identity rules and must
  differ from every instance name, including the names `repeat` generates (KF301).
- `uri` is a path relative to the document, or `model://name`, which looks for `name`
  in the document's directory and then its `models` folder. It names an SDF file or a
  directory with a `model.sdf`. Nothing outside the document's directory is read
  (KF107), absolute paths are KF108, and `http(s)://`, Fuel and `package://` URIs are
  KF109; a missing file is KF106. No search path or environment variable is consulted.
- `pose` places the model in the world (`<include><pose>`), like an instance pose.
- `anchors` lists links, frames or joints of the model that you mean to refer to; each
  must exist in the file (KF117). They are recorded and reported, not used to compute
  anything yet.

The file must hold exactly one `<model>`. It is parsed with `defusedxml` (DTDs, entities
and external references refused) after the file size, the element count and the nesting
are bounded (KF117); an `<include>` chain that loops or is deeper than 8 files is KF118
with the chain in the message. Nested includes are followed only to collect names and
hashes, and only inside the document's directory; any other include is recorded as not
inspected. Plugins, sensors, nested models and lights are listed (KF415) and never run.

Queries and assertions that name something inside an external model fail with KF208 and
name the placement pose and the declared anchors instead; they never report a pass. URDF
cannot place an SDF model, so it leaves externals out and says so. `kinforge diff` compares
the uri, pose, anchors and the SHA-256 of every file read. See
[build outputs](build-outputs.md#external-sdf-models).

### Not covered yet

`kinforge diff` does not yet compare instance `static`, so a change to that flag
alone is invisible to it until a follow-up adds it. It compares body `inertial`,
geometry `origin`, joint `effort` and `velocity` limits, `repeat`, `attach`,
`external_models`, component pins, the SHA-256 of component files and parameter values.
