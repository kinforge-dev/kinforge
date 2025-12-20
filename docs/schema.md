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

Schemas are **backward compatible** within a major version.
Breaking changes require a new major version.

---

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
  "name": "industrial_arm",
  "root": "base",
  "bodies": [ ... ],
  "joints": [ ... ]
}
```

# Instance Fields
| Field            | Description                |
| ---------------- | -------------------------- |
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
