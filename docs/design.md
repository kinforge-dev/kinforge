# Kinforge Design

This document explains the architectural decisions behind Kinforge.
For observed CLI and exporter behavior, see the [1.1.1 release baseline](baseline-1.1.1.md).
For what the project claims, what evidence each claim has and what is still unassessed,
see the [project assessment](assessment.md).

It is intended for:
- maintainers
- contributors
- future refactors

---

## High-Level Architecture

Kinforge is a **compiler**, not a simulator.

![Architecture](https://www.plantuml.com/plantuml/svg/7Saz2iCm343XNQVGs4xTxINGD90CJOZf0OGhYC5_o3Bq-A4Pt_U6fYJQKqGIVmHbhrqOBWMpkFMDpX-So8BPI1gB1VEaN7Bm577U_rbI3V4whryjeYmDRswSy86VVPpk5fgM2WFdRq_n1000 "architecture")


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

    ![Link Frames vs Geometry Frames](https://www.plantuml.com/plantuml/png/BOnH2i8m40N_FSKxX_qf20f5g3S8WMxQfSb6DbkXjnVZ_Wt3C6Epg7QKZCooXwInK0kV5bQgXKnFLnS0w6sdwoigYU79iWz_CrKMmwoyihYwRPoNtk3-kxX--1fpIeriy7TzTnX9bgFaBm00 "link_frames_vs_geometry_frames")
Rules:

- joint pose positions the child link

- visual/collision pose positions geometry

- offsets are never duplicated

- geometry origin is one rule for SDF and URDF: boxes, spheres and meshes are centred on the link origin, and a cylinder starts at the link origin and extends along +Z (centre at `length / 2`). No rule depends on a link's name

/
## Why Frames Are Exported as Fixed Links?

SDF and URDF treat frames inconsistently.

To ensure compatibility, Kinforge exports frames as:

- a massless link

- a fixed joint

    ![Frames as Fixed Links](https://www.plantuml.com/plantuml/png/SoWkIImgAStDKN0hIinDBLP8B5Pmown8JL7moSpBBkPIK51G02i1iwoSybCghI5Ci7gmAfW0M9jNVcPUYJLKNtu1cE6GcfTIcfi30000 "Frames as Fixed Links")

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

![Joint States as Sidecar Files](https://www.plantuml.com/plantuml/png/FOsn2i8m443t-ueRqq74DHaiM0iwgBI8emHxnTCq2SbLxDyB6TmUl0UlpcAJp9E30g0lDcN2Oty-eVfiAWDw5wR8Zb027Ze3Ul-D8GdsJRk-Tarh07X4nPw5hRk_0dl9w8DVqHHbsLOeJ_Ae5ieL8EfROY4i6MQnGfXve8TDPMg0N2PKFfIuVtFy-p1BdCK0-O57W2mXGar-c2Vt0m00 "Joint States as Sidecar Files")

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

![Assemblies vs Instances](https://www.plantuml.com/plantuml/png/SoWkIImgAStDuN8iBaxDJSgfL001NLqxCEsPLroIc9USIa3M8JKlfJGt1m00 "Assemblies vs Instances")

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

## Kinematic graph validation

`KinematicGraph.validate()` accepts a forest of directed trees. A body may
have several children but at most one incoming joint. Parallel edges and
distinct parents produce separate errors. Closed mechanisms are outside
this profile. `require_single_root()` also checks that the forest has one root.

Validation indexes incoming and outgoing joints in a single pass, then runs
an iterative depth-first search starting at every unfinished body. The active
path records each joint, so a rootless cycle produces a witness such as
`left -[hinge]-> right -[return]-> left`. Each body finishes once and each
outgoing edge is visited once. Time and auxiliary space are O(V + E).

## Compiler guarantees

```mermaid
flowchart LR
    A[Load v0 or v1] --> B[Resolve references and assemblies]
    B --> C[Implicit tree]
    B --> D[Expand placements]
    D --> E[Attach v1 initial state]
    E --> F[Validate compiled model]
    C --> F
    F --> G[Target preflight and export]
```

1. The loader checks document shape and numeric values. The v1 adapter
   separates instance state and validates the shared v0 fields.
2. Both compilers check source endpoints before filtering frames, validate
   every assembly and reserve names before expanding placements.
3. With no instances, the unqualified model must be a single tree. With
   placements, each instance carries its own root and optional initial state.
4. Before returning, both compilers check values, the entire graph, roots
   and frame attachments. Failures raise `CompileError`. Neither compiler
   writes files. Callers can rely on these checks without a separate
   validation phase.
5. Exporters recheck mutable models before writing. URDF accepts an implicit
   tree. SDF needs explicit placements to identify models and reports
   [KF401](diagnostics.md) before creating any output directories. The CLI
   writes state sidecars only after successful export.

## Instance ownership and lookup

Each placement records local template names and their flattened keys as
it expands. The exporter builds one link name for each owned body, then
looks up both joint endpoints and frame attachments in that same map.

```mermaid
flowchart LR
    A[arm_base template] --> B[arm1 members]
    A --> C[arm2 members]
    B --> D[arm1/arm_base]
    C --> E[arm2/arm_base]
```

Existing qualified lookups still work. Use the local member map when the
namespace is unknown or contains multiple segments.

```python
body = model.bodies["arm1/arm_base"]
owned = model.members_for("arm1")
assert model.bodies[owned.bodies["arm_base"]] is body
shoulder = model.joints[owned.joints["shoulder"]]
tool = model.frames[owned.frames["tool0"]]
```

SDF consumers should update repeated prefixes such as `arm1/arm1/arm_base`
to `arm1/arm_base`. The URDF spelling and local keys in the state JSON
stay the same. For older hand-built Python models without member maps,
a single instance owns all objects. Multiple placements use the component
reachable from each root.

The top-level dictionaries remain available for existing callers. Member
maps and compiled initial positions are read-only snapshots. To change a
placement or its state, edit the input document and compile again. Use
`dict(instance.initial_joints or {})` for a writable copy. Frozen geometry
and pose values contain tuples, so reusing a template cannot couple later
edits to existing placements.

See [pose and transform conventions](transforms.md) for composition order and units.

See [reproducible build outputs](build-outputs.md) for byte comparisons and failure recovery.
