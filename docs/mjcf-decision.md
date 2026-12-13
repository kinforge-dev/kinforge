# MJCF prototype decision

**Defer MJCF as a supported target.** Keep `render_mjcf(model)` as a Python
prototype. The checked-in examples establish that a bounded mapping is
possible. The #66 assessment evidence available for this prototype does not
establish user demand, and the XML tests do not establish MuJoCo conformance.
A supported target needs both a workflow that benefits from the exporter and
repeatable evidence from MuJoCo itself.

| Area | Prototype coverage | Work needed for a supported target |
| --- | --- | --- |
| Body and site poses | Nested bodies represent joint origins. Sites represent frames. Each explicit instance places one distinct fixed-base tree. A single implicit tree starts at identity. | Verify names, placements, and body and site orientations in MuJoCo across the supported loader versions. |
| Joints | Fixed connections have no MJCF joint. Revolute and prismatic joints become hinge and slide with normalized axes. Complete ranges are in radians or meters. An absent range leaves the joint unlimited. | Compare motion at nonzero states and behavior near limits. Define initial-state and sidecar handling. |
| Geometry and mass | One centered primitive per body and an explicit positive geom mass from the body. Matching visual and collision shapes share a geom. Visual-only geometry has contacts disabled. A collision-only primitive is rendered as the geom. | Establish placement, contact and rendering conventions for distinct shapes. Validate mass, center of mass and inertia after MuJoCo compilation. |
| Verification and maintenance | Standard-library XML construction, deterministic serialization, and a local pose oracle. | Maintain a pinned optional MuJoCo CI job, versioned fixtures, numerical tolerances and a capability policy for long-term support. |

The subset uses scalar-first quaternions, box half-extents, cylinder radius
and half-length, and sphere radius. See the [MuJoCo XML reference](https://mujoco.readthedocs.io/en/3.3.1/XMLreference.html) and
[frame orientation conventions](https://mujoco.readthedocs.io/en/3.0.0/modeling.html#frame-orientations).

The renderer raises `ExportError` for meshes, missing or non-positive mass,
missing primitive geometry, distinct visual and collision shapes, one-sided
or degenerate ranges, and worlds without a unique placement per root. It
exports geometry centered at the body origin and uses the zero joint
configuration. Authored inertial tensors, centers of mass, joint-state
sidecars, actuators, free roots, and simulator plugins are outside the
prototype. Dynamics inferred by MuJoCo from the generated geoms would
require separate verification.

The pose oracle decodes emitted XML quaternions and composes the nested
body and site poses. It checks a `1e-9` m position tolerance and
`1e-12` absolute tolerance on rotation matrix entries for `simple_arm`,
`industrial_arm`, `dual_arm`, and the mixed hinge-and-slide fixture.
The local CPython 3.12 run measured maximum errors of `2.22e-16` m
in position and `3.33e-16` in a rotation matrix entry.
The tests also verify deterministic bytes after reordering model entries.

For conformance, an optional CI job should use a pinned MuJoCo release to
load the rendered XML, run forward kinematics at zero, authored initial
state, and a nonzero configuration, and compare body and site poses against
Kinforge. Record maximum translation and rotation errors, loader failures,
and resolved mass and inertia properties. Keep simulator installation out
of the default environment.
