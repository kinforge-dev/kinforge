# Kinforge Examples

This directory contains user-facing examples demonstrating how
Kinforge can be used to model robots and environments.

Examples are part of the Kinforge API and are kept stable.

---

## simple_arm.json

A minimal robot arm example.

Demonstrates:
- basic bodies and joints
- simple kinematic chains
- SDF export

Best for learning the schema structure.

---

## kuka_like_arm_v1.json

A full industrial arm example using schema v1.

Demonstrates:
- joint limits
- frames (`tool0`)
- default joint states (sidecar file)
- assemblies and instances
- namespacing

Best for realistic robot modeling.

---

## warehouse_world.json

A complete autonomous warehouse scene.

Demonstrates:
- static environment objects (floor, shelves)
- mobile robots as rigid bodies
- multiple instances of the same assembly
- namespacing across object categories
- frames for sensors (e.g. lidar mounts)

This example intentionally avoids controllers or kinematics.
Kinforge models **structure only**.
