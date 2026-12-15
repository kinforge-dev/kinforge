# 0001: narrow-phase distance backend

**Decision: keep the in-house implementation. No distance dependency, no `geometry`
extra.** Kinforge answers "how far apart are these two primitives?" with
`kinforge/analysis/narrow_phase.py`: GJK for the separation and EPA for the penetration
depth of boxes, spheres and cylinders, in pure Python. `python-fcl` and `coal` were
compared and not adopted; each would add a compiled dependency for shapes Kinforge already
resolves and for meshes it deliberately reports as unavailable.

Status: accepted by the issue's owner brief (#44) and recorded here so the optional-backend
steps of that issue (a `geometry` extra, a lazy backend with `available()`, a CI matrix
entry for `.[geometry,test]`, and distribution and audit checks for the extra) are
superseded rather than forgotten. Reopen it if a requirement below changes.

## What Kinforge needs

- Exact distance, or penetration depth, between **box, sphere and cylinder** collision
  (else visual) primitives at one named configuration, to a documented tolerance
  (`DEFAULT_TOLERANCE_M`, 1e-9 m).
- A deterministic answer, the same bytes everywhere, on Python 3.10 to 3.15 on Linux and macOS
  with no compiler.
- An explicit `unavailable` for anything it cannot answer (meshes, scaled primitives, a body
  with no geometry), never a pass.

## Candidates

Metadata read from PyPI (`pypi.org/pypi/<name>/json`) on 2026-12-14; sizes are the compressed wheels.

| | `python-fcl` | `coal` | In-house (`narrow_phase.py`) |
| --- | --- | --- | --- |
| Version checked | 0.7.0.11 (uploaded 2026-04-08) | 3.0.3 (uploaded 2026-05-21) | this repository |
| Licence | BSD | BSD-3-Clause | Apache-2.0 (the project's) |
| Python (metadata) | `>=3.9`; classifiers list 3.7 to 3.12 | `>=3.9` | 3.10 or newer |
| Wheels for CPython 3.10 to 3.14, Linux | manylinux x86_64 and aarch64 | manylinux x86_64 and aarch64 | not needed (pure Python) |
| Wheels, macOS | x86_64 and arm64 | x86_64 and arm64 | not needed |
| CPython 3.15 wheels | **none** | **none** | works |
| Source distribution | none on PyPI | yes (1.5 MB) | n/a |
| Runtime dependencies | `numpy` (3.12 and newer: `>=1.26`) | `libcoal`, `eigenpy`, `cmeel`, `cmeel-boost`, `cmeel-assimp`, `cmeel-octomap`, `cmeel-qhull` | none |
| Install size (wheels) | about 4.7 MB (Linux x86_64, cp312), 1.6 MB (macOS arm64), plus numpy | about 66 MB (Linux x86_64, cp312), 51 MB (macOS arm64), of which `cmeel-boost` is 36 and 31 MB | 0 |
| Shapes | boxes, spheres, cylinders and more (capsules, cones, ellipsoids, convex, meshes, octrees) | the same family, with a maintained successor of FCL | boxes, spheres, cylinders; the rest is `unavailable` |
| Precision | iterative GJK and EPA with a request tolerance | the same, with a request tolerance | GJK stops at a certified gap of 1e-10 m (iteration cap 1000); closed-form tests at 1e-9 m |
| Determinism across platforms | floating point of a compiled library, per build | the same | the same pure-Python arithmetic everywhere |

What was **not** measured here: the numerical accuracy of `python-fcl` and `coal` (their
tolerance parameters and defaults are documented upstream and must be re-checked before
anyone adopts them), and the installation of either on Python 3.15 (there are no wheels, so
it would build from source or fail). The in-house numbers below were measured.

Measured, Python 3.12.4: `distance()` takes a median of 0.12 ms per pair and 0.21 ms at the
95th percentile on the warehouse example (21 pairs of boxes and cylinders).

## Why in-house

1. **Coverage matches the need.** The three primitives are what Kinforge exports; meshes have
   no collision answer in either exporter and stay `unavailable` with either backend unless
   a mesh model and tolerance policy are designed separately.
2. **Dependency weight.** `coal` pulls in about 66 MB of compiled packages on Linux for a
   feature that runs in 0.1 ms per pair in pure Python. `python-fcl` is lighter but has no
   wheel for 3.15, no source distribution, and a Cython build requirement.
3. **Support matrix.** The core runs on Python 3.10 to 3.15. Neither candidate has a 3.15
   wheel today, so adopting one would shrink what the optional feature supports.
4. **Reproducibility.** Distances feed assertions that gate builds. One pure-Python
   implementation gives the same answer on every platform; two backends would need a policy
   for disagreement.
5. **Verification is local.** The closed forms (cube gaps, sphere against a box rotated 45
   degrees, cylinders, touching and penetrating cases) are tested in `tests/test_distance.py`
   without a second implementation, and a randomized symmetry test guards the cylinder
   support function.

## Consequences

- No `geometry` extra, no lazy import, no `available()` and no CI matrix entry for it. The
  distribution check already asserts that a plain install has only `pydantic` and
  `defusedxml`; nothing is added to `audit-dependencies.sh`.
- `unavailable` stays the answer for meshes and scaled primitives. The `clearance`,
  `min_clearance` and `collision_free` assertions and `kinforge lint` report such bodies as
  unchecked, never as passing.
- **What would reopen this:** a requirement to check mesh geometry, capsules or convex hulls;
  a need for thousands of pairs per second that profiling shows the pure-Python path cannot
  meet; or maintained 3.15 wheels together with an accuracy comparison that shows an
  in-house result off by more than the documented tolerance. Then a backend would be an
  optional extra behind `available()`, with this record updated and the in-house code kept as
  the test oracle.
