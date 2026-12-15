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

`scripts/bench_broadphase.py [--grid N] [--spacing M ...] [--margin M]` reproduces
the pair counts on an `N × N` grid of the warehouse carts (two bodies each) and
prints the body pairs, the connected pairs that are excluded by default, the
candidates and their share. With the defaults (10 × 10, spacings 2 m and 0.01 m)
a 2 m spacing keeps zero of 19,900 body pairs, and a 0.01 m spacing keeps
19,800 pairs; the 100 excluded pairs are the directly connected cart and payload
links. The output is deterministic and `cart_grid` can be reused by a scaling
harness. Candidates are an upper bound on contacts, never proof of one.

`world_bounds(..., role=...)` chooses the geometry: `"collision"` or `"visual"`
bounds only that role (a body without it has no geometry), and the default
`"any"` uses collision geometry with a visual fallback, which is what the narrow
phase measures. Pass `kinematics=` to reuse a configuration that is already
resolved. The report records the role.

### Differences from the original plan (#43)

The issue sketched `kinforge/geometry/{bounds,broadphase}.py` with `local_aabb`,
`world_aabb` and an `Unresolved` type. The implementation differs on purpose:

- **Location.** It lives in `kinforge/analysis/bounds.py`, next to the narrow
  phase and the overlap explanation, because those are the package's other
  consumers and none of them needs a second geometry package.
- **Cylinder bound.** The issue's `world_aabb` (centre plus `|R| · h` of a local
  box) bounds a cylinder by its enclosing box, which is looser. The shipped bound
  projects the disk and the half-length separately, which is exact for the
  cylinder's axis-aligned extent and still conservative. `local_aabb` and
  `world_aabb` are therefore private (`_primitive_aabb`); nothing outside the
  module needs them.
- **Unresolved bodies.** `BodyBounds` carries the reason (`mesh`,
  `primitive_scale` or `no_geometry`) instead of a separate `Unresolved` value, so
  a report can list every body, resolved or not.
- **Candidate pairs.** `candidate_pairs(model, bodies, ...)` takes the compiled
  model because the default policy needs its joints to exclude connected links,
  and it returns a sorted tuple instead of yielding lazily. The sweep still
  touches only neighbouring intervals, so a sparse scene does not enumerate all
  pairs; only the candidates are materialized.
- **Connected links.** Directly jointed links and fixed-joint groups are excluded
  by default (`include_connected=True` keeps them), which the issue's "keep
  same-instance pairs" does not say; unrelated same-instance pairs are kept.

## Narrow-phase distance

`kinforge.analysis.distance(model, a, b, mode=..., overrides=...)` returns the
exact signed clearance between two bodies at one named configuration, and
`pair_distances(model, margin=...)` runs it on the broad-phase candidates.
There is no dependency: the query is a pure-Python GJK for separation and EPA
for penetration depth. [Decision 0001](decisions/0001-distance-backend.md) compares it
with `python-fcl` and `coal` and records why no backend is adopted.

- **Shapes and placement.** Boxes, spheres and cylinders, placed with the same
  rule as the bounds and both exporters: boxes and spheres are centred on the
  link origin, and a cylinder starts at the link origin and extends along +Z.
  Collision geometry is used, with a visual fallback.
- **Result.** `DistanceResult(a, b, status, distance_m, tolerance_m, exact,
  witness, reason)`. `distance_m` is the gap in metres when `separated`, within
  `tolerance_m` of zero when `touching` (default `1e-9` m), and `-depth` when
  `penetrating`. `witness` holds the closest world points on each body for a
  separated pair.
- **Accuracy.** Sphere queries are exact (a point core plus a radius).
  Separation is certified: GJK stops when its own bound says the gap is within
  `1e-10` m of the true value. The cylinder support point is built from the
  link's X and Y axes, so it stays on the cylinder for every direction,
  including ones almost parallel to its axis. Penetration depth is exact for
  boxes and spheres, and for cylinders it matches closed forms to about `1e-9` m.
  Randomized tests check sphere-versus-tilted-cylinder results against the
  point-to-cylinder closed form in both argument orders, and `d(a, b) = d(b, a)`
  over random rotated pairs. `exact=False` marks a solver that stopped before
  its tolerance: a separated `distance_m` is then an upper bound on the gap, and
  a penetrating one a lower bound on the depth.
  Witness points on curved rims are accurate to about `1e-7` m, looser than the
  distance itself.
- **Unavailable.** Meshes, scaled primitives, bodies without geometry and
  unknown bodies return `status="unavailable"` with a `reason` and no distance.
  `shortfall_m(minimum_m)` returns `None` for them, so they can never be read
  as a passing clearance check.
- **Scope.** Every result and report says `"scope": "single configuration"`.
  It says nothing about motion between configurations or about hardware.
  Distances are in metres.

## Overlap and clearance explanations

`kinforge.analysis.explain_overlaps(model, required_clearance_m=..., exclude=...)`
runs the narrow-phase distance on the broad-phase candidates of one named
configuration and explains every pair closer than the requirement. With the
default requirement of zero only penetrations are reported, and touching is
allowed.

- **Findings** are grouped by the two owning instances. Each side carries its
  qualified body key, owning instance, assembly, local body name, the template
  pointer (`/model/bodies/<i>`) and the placement pointer (`/instances/<j>`).
  A finding gives the kind (`penetration`, `contact` or `too_close`), the
  measured distance, the requirement, the shortfall and, for a penetration, the
  depth. Two carts from one template are told apart by their placements.
- **Suggestions** give the smallest translation (world frame, metres) that
  restores the requirement: move the second body by it, or the first by its
  negative. A suggestion names the placement to edit, or none when both bodies
  belong to one instance.
- **Not checked.** Pairs the broad phase skips stay in the report with a reason:
  `explicit_exclusion` (the reason you gave, which is mandatory),
  `adjacent_link`, `rigid_group`, and bodies with `no_geometry`, a `mesh` or a
  `primitive_scale`. Pairs the narrow phase could not answer are `unavailable`.
  A pair cleared by its bounds needs no query and is not listed.
- **Scope.** A report says "single configuration" and gives distances in
  metres. It does not verify motion.

`tests/fixtures/pedestal_conveyor.json` places two unit boxes 0.082 m apart:
against a 0.15 m requirement the report shows a 0.068 m shortfall and the repair
of moving only the conveyor by +0.068 m. `pedestal_conveyor_fixed.json` moves
the conveyor placement by 0.1 m and passes. The reviewed reports are in
`tests/golden/*.overlaps.json`, and CI never refreshes them.
