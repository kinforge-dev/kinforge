# Kinforge Design

This document explains the architectural decisions behind Kinforge.

It is intended for:
- maintainers
- contributors
- future refactors

---

## High-Level Architecture

Kinforge is a **compiler**, not a simulator.

![Architecture](//www.plantuml.com/plantuml/png/SoWkIImgAStDuG8pkAoyWltz58AJCr9p4wsvh08IYufJYu0CvyIy_BpCvCGS1SyW43S_jo0p1opZMb6GNrIIMbIie17iugQWhn0QvEAcQGqqBx-0oo4rBmLeE000)

```plantuml
@startuml
start
:JSON Schema;
:Parser;
:Canonical IR;
:Compiler;
:Exporters (SDF / URDF);
stop
@enduml
```

## Why an Internal Representation (IR)?

Direct JSON → SDF translation leads to:

- duplication

- fragile exporters

- inconsistent behavior

Instead, Kinforge compiles JSON into a canonical IR:

- bodies

- joints

- frames

- instances

validated graph

Exporters only consume IR.

## Geometry Semantics

### Link Frames vs Geometry Frames

- Link frame is defined by joints
- Geometry is positioned **inside the link**

    ```plantuml
    @startuml
    start
    :Parent Link;
    :Joint Origin;
    :Child Link Frame;
    :Geometry Offset;
    stop
    @enduml
    ```
Rules:

- joint pose positions the child link

- visual/collision pose positions geometry

- offsets are never duplicated

/
## Why Frames Are Exported as Fixed Links?

SDF and URDF treat frames inconsistently.

To ensure compatibility, Kinforge exports frames as:

- a massless link

- a fixed joint

    ```plantuml
    @startuml
    start
    :Body;
    :Frame Link;
    :Fixed Joint;
    stop
    @enduml
    ```
Benefits:

- works in Gazebo

- works in ROS

- works in URDF

- sensors/plugins attach cleanly


## Joint States as Sidecar Files

SDF/URDF describe structure, not state.

Embedding joint angles would:

- violate semantics

- break portability

Instead:

```plantuml
@startuml
Model.sdf
joint_states.json
@enduml
```

Benefits:

- controllers/simulators apply state

- allows for partial instantiation

- preserves portability

This keeps:

- structure static

- state dynamic

- Kinforge simulator-agnostic

## Deterministic Output

Kinforge guarantees:

- stable ordering

- reproducible files

- golden-file testing

This enables:

- regression tests

- diffs

- CI safety

## Assemblies vs Instances

```plantuml
@startuml
Assembly     -->     Instance
Assembly     -->     Instance
@enduml
```
- Assemblies are templates

- Instances are concrete placements

- Namespace prevents collisions

## Validation Strategy

Validation occurs at multiple levels:

- Schema validation (JSON)

- Graph validation (IR)

- Export-time checks

Errors fail early and explicitly.

## Non-Goals

Kinforge intentionally does not include:

- controllers

- sensors

- Gazebo plugins

- ROS launch files

Those belong in downstream tooling. Kinforge is a compiler, not a simulator.
