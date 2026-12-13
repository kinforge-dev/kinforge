# World-space geometry bounds

Call `kinforge.analysis.world_bounds(model)` on a compiled model. It uses
[forward kinematics](transforms.md) with the default joint configuration.
Pass `mode="zero"` for the zero configuration or `overrides` keyed by
qualified joint names to replace selected joint positions. The report
records the mode and overrides. Lengths and prismatic positions use metres,
and revolute positions use radians.

Each body contributes its collision geometry, with visual geometry used
when collision geometry is absent. Boxes and spheres are centred at the
link origin. Cylinders start at the link origin and extend along local
+Z, so a cylinder of length `L` has local centre `(0, 0, L/2)`. A geometry
that carries its own `origin` (schema 1.1, or read from a URDF) is placed there
instead. The
bounds use the resulting world-space shape. For a rotated cylinder, the
projection along each world axis adds the contribution from the radius
of the disk to the contribution from the half-length of the cylinder.
[Geometry-origin decision (#43)](https://github.com/kinforge-dev/kinforge/issues/43),
[exporter geometry origins (#33)](https://github.com/kinforge-dev/kinforge/issues/33).

The report contains individual body bounds, instance unions based on
compiled membership, and the world union. Meshes and scaled primitives
have unresolved extents. Their records identify the reason, and aggregate
records list unresolved body names alongside the union of known extents.
Bodies with neither kind of geometry are reported as having no geometry.
An aggregate with no known extents has a null bound.

## Candidate pairs

The broad phase uses a sweep along the axis with the widest spread. Touching
AABBs survive at zero margin. `padding` expands each known bound along all
three axes, and the optional `margin` admits pairs whose padded AABBs are
within that Euclidean distance. Each candidate includes its two qualified
body names, owner instances, and the lower bound on separation from the
padded AABBs. Broad-phase candidates can include shapes that are separated,
and a report with unresolved bodies gives only partial coverage.

Directly jointed links and links in the same connected group of fixed joints
are excluded by default. `include_connected=True` includes both categories.
Same-instance pairs otherwise participate, and `exclude` can suppress
specific pairs in either order. A separate `candidate_pairs(model, report.bodies,
...)` call can apply a different pair policy to existing bounds.

In a local check with a 10 × 10 grid of warehouse carts, a 2 m spacing
retained zero of 19,900 possible body pairs. A 0.01 m spacing retained
19,800 pairs. The 100 excluded pairs in the dense grid were the directly
connected cart and payload links.
