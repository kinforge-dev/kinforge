# Kinforge JSON Schemas

This directory contains **versioned JSON Schema files** for Kinforge input documents.

Kinforge schemas are designed to be:
- **SDF-first** (SDF is the most expressive target)
- **human-friendly** (semantic JSON, not XML-shaped JSON)
- **strictly validated** (catch errors before Gazebo/URDF parsers do)
- **forward-compatible** via explicit versioning

## Versioning policy

- The input document must declare a schema version, e.g. `"version": "0.1"`.
- Schemas are **immutable**: once released, a schema file must not change.
- Changes are made by introducing a **new schema version** (e.g. `v1.json`).

## Available schemas

- `v0.json` — Kinforge schema version `0.1` (initial public draft)
- `v1.json` — version `1.0`, including per-instance joint defaults
- `v1.1.json` — version `1.1`, adding optional body `inertial` and instance `static`

See the [compatibility matrix](../../docs/schema.md#schema-and-runtime-compatibility)
for the runtime rules and offline checks.

## Quick start

Validate an input JSON file against the schema using `check-jsonschema`:

```bash
pip install check-jsonschema
check-jsonschema --schemafile kinforge/schema/v0.json examples/simple_arm.json
```

## Top-level fields for 0.1

| Field        | Type   | Required | Description                                 |
| ------------ | ------ | -------- | ------------------------------------------- |
| `version`    | string | ✅        | Schema version, must be `"0.1"`             |
| `model`      | object | ✅        | Core building blocks (bodies/joints/frames) |
| `assemblies` | array  | ❌        | Named reusable subgraphs                    |
| `instances`  | array  | ❌        | Composition layer (instantiate assemblies)  |

model

model defines reusable primitives. It does not directly create a “final robot” unless used by an assembly/instance.

| Field    | Type  | Required | Description                           |
| -------- | ----- | -------- | ------------------------------------- |
| `bodies` | array | ✅        | Rigid bodies (URDF links / SDF links) |
| `joints` | array | ❌        | Kinematic connections between bodies  |
| `frames` | array | ❌        | Massless attachment frames            |

Bodies

A body represents a rigid link. In v0, geometry is simplified to one visual and one collision geometry.

Minimal body:

```bash
{ "name": "base" }

```

Body with geometry:

```
{
  "name": "base",
  "mass": 5.0,
  "visual": { "type": "box", "size": [0.3, 0.3, 0.1] },
  "collision": { "type": "box", "size": [0.3, 0.3, 0.1] }
}
```

Notes:

Units are meters, kilograms, radians.

mass is optional. (Exporters may treat missing mass as static, depending on target.)

Joints

A joint connects two bodies.

```bash
{
  "name": "shoulder",
  "type": "revolute",
  "parent": "base",
  "child": "arm",
  "origin": { "xyz": [0, 0, 0.1], "rpy": [0, 0, 0] },
  "axis": [0, 0, 1],
  "limits": { "lower": -3.14, "upper": 3.14 }
}
```

Supported joint types (v0):

fixed

revolute

prismatic

Frames

Frames are massless coordinate frames attached to a body (useful for sensor mounts/tool frames).

```bash
{
  "name": "tool0",
  "attached_to": "arm",
  "pose": { "xyz": [0, 0, 0.2], "rpy": [0, 0, 0] }
}
```

Assemblies

Assemblies group bodies and joints into reusable modules.

```bash
{
  "name": "simple_arm",
  "root": "base",
  "bodies": ["base", "arm"],
  "joints": ["shoulder"]
}
```

Instances

Instances instantiate an assembly (optionally with a namespace and a root pose).

```bash
{
  "name": "arm1",
  "assembly": "simple_arm",
  "namespace": "arm1",
  "pose": { "xyz": [0, 0, 0], "rpy": [0, 0, 0] }
}
```

Philosophy

Kinforge JSON is meant to describe intent (bodies, joints, assemblies) rather than mirror XML structure.
Kinforge then compiles that description into target formats like SDF/URDF.
