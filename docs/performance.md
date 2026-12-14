# Performance

Measured with `benchmarks/analysis.py`. This page records numbers, what they
show and proposed budgets. No time budget is enforced in CI: the machine was
shared and noisy, so a noise policy comes first (see the end of this page).

## Method

```bash
python -m benchmarks.analysis --family cells --sizes 100,200,400,800,1600,3200 --repeat 5
python -m benchmarks.analysis --family chain --sizes 10,20,40,80,160,320,640,1000,2000,4000,8000 --repeat 5
# the same with the cyclic garbage collector off:
python -m benchmarks.analysis --family chain --sizes 1000,2000,4000,8000 --repeat 5 --no-gc
# cProfile one stage at the largest size:
python -m benchmarks.analysis --family chain --sizes 4000 --profile compare
```

- `cells(n)`: n placements of the `arm` assembly of `examples/dual_arm.json`
  (2 bodies, 1 joint, 2 frames each).
- `chain(n)`: one assembly with a serial chain of n revolute joints.
- Stages: `load` (`load_document`), `compile` (`compile_v1`), `fk`
  (`forward_kinematics`), `inspect` (`inspect_model`) and `compare`
  (`review.diff.compare`, two files that differ in one body mass and one pose,
  including loading and compiling both), `lint` (`lint.run_rules` with the
  default rules) and `impact` (`review.impact.analyze` of a diff that moves the
  root, so every body and frame is traced; the diff itself is computed once, outside
  the timing).
- Best of 5 in-process runs with `time.perf_counter`, Python 3.12, one Apple
  Silicon laptop with other jobs running (load average 6 to 8). Treat absolute
  times as indicative and ratios as the result.

## Results

Growth per doubling of the size, best of 5. A linear stage shows 2.0x.

| Family | Stage | Time at largest size, gc on | Growth per doubling, gc on | Growth per doubling, gc off |
| --- | --- | --- | --- | --- |
| cells, 3200 (16,000 entities) | load | 12 ms | 1.9 to 2.1x | 1.8 to 2.1x |
| | compile | 96 ms | 2.0 to 2.5x | 1.96 to 2.06x |
| | fk | 124 ms | 2.0 to 2.1x | 2.0 to 2.1x |
| | inspect | 190 ms | 2.0 to 2.3x | 1.96 to 2.10x |
| | compare | 366 ms | 2.0 to 2.7x | 1.96 to 2.09x |
| | lint | 56 ms | 2.0 to 2.2x | 1.95 to 2.08x |
| | impact | 758 ms | 2.0 to 2.1x | 1.99 to 2.02x |
| chain, 1000 joints | load | 9 ms | 1.7 to 2.1x | 1.7 to 2.1x |
| | compile | 21 ms | 1.8 to 2.2x | 1.8 to 2.1x |
| | fk | 16 ms | 1.9 to 2.0x | 1.9 to 2.0x |
| | inspect | 19 ms | 1.9 to 2.0x | 1.9 to 2.1x |
| | compare | 96 ms | 1.8 to 2.1x | 1.8 to 2.0x |
| | lint | 8 ms | 1.8 to 2.0x | 1.8 to 2.1x |
| | impact | 84 ms | 1.9 to 2.0x | 1.9 to 2.0x |
| chain, 8000 joints | compare | 1.7 s | 2.3 to 2.8x above 2000 joints | 2.0 to 2.1x |
| | impact | 744 ms | 1.9 to 2.3x | 1.99 to 2.04x |

With the collector off, every stage of both families grows by 1.8 to 2.1x per
doubling from 10 to 8000 joints and from 100 to 3200 placements. The work is
linear. That holds for `impact` only since the fix below.

## Impact analysis was quadratic on deep chains, and is fixed

The first measurement of `impact` showed 3.0 to 4.0x per doubling on a chain from
640 joints, with the collector off as well (20.6 s at 8000 joints), so it was an
algorithm. `cProfile` found two causes, both in `kinforge/review/impact.py`:

1. `dependency_index` listed every body's descendants up front: 4,005 calls to
   `KinematicGraph.descendants` for a 2,000-joint chain, 4 million list
   extensions. An analysis only asks about the bodies a change touches, so the
   index is now filled in the first time each entry is read.
2. `_local` found the pose an entity has in its parent by scanning every joint
   for the one that ends at it, once per impacted entity. Three lookup tables are
   now built once per model (the first joint or instance wins, as the scan did).

| Chain, collector off | 1000 joints | 2000 | 4000 | 8000 |
| --- | --- | --- | --- | --- |
| before | 368 ms | 1.31 s | 5.03 s | 19.8 s |
| after the first fix | 91 ms | 202 ms | 481 ms | 1.39 s |
| after both | 74 ms | 151 ms | 305 ms | 607 ms |

Both changes leave the output unchanged: `analyze` gives byte-identical JSON before
and after on chains and cells, for a one-body edit and for a moved root. The
tests `test_dependency_index_matches_an_eager_walk_and_is_lazy`,
`test_analysis_walks_only_the_bodies_a_change_touches` and
`test_impact_scans_the_joints_a_fixed_number_of_times` count work, not time.
The last one fails on the earlier code (51 scans of the joints for a 20-joint chain
against 91 for a 40-joint one) and passes now (the same count for both).

## What is superlinear, and why

With the cyclic garbage collector on, `load`, `compile` and `compare` rise to
2.5 to 4x per doubling from about 4000 joints or 3200 placements. Turning the
collector off removes it (chain, 4000 to 8000 joints: load 4.0x to 2.0x,
compile 2.5x to 2.1x). The growth is CPython's collector rescanning an
ever larger set of live objects while the pipeline allocates, not an algorithm
in Kinforge. `forward_kinematics` and `inspect_model` allocate fewer long-lived
objects and stay near 2.0x.

No fix was made: disabling or tuning the collector inside a library is not safe
for callers, and no local change to Kinforge removes it. A caller that
processes models with tens of thousands of entities can wrap the call in
`gc.disable()` or call `gc.freeze()` after loading. The structural tests in
`tests/test_analysis_scaling.py` guard the part Kinforge controls: each joint
is composed and compared once, `validate()` runs once per analysis call, `lint`
evaluates each rule once whatever the size, and `impact` scans the joints a fixed
number of times.

## Proposed budgets

Not enforced. Each is about 3 times the median measured here, to absorb noise
on shared runners.

| Case | Stage | Budget |
| --- | --- | --- |
| chain, 1000 joints | load, compile | 30 ms, 70 ms |
| chain, 1000 joints | fk, inspect | 50 ms, 60 ms |
| chain, 1000 joints | compare (two files) | 300 ms |
| cells, 1600 placements | compile, fk | 120 ms, 180 ms |
| cells, 1600 placements | inspect, compare | 250 ms, 400 ms |
| chain, 1000 joints | lint, impact | 25 ms, 250 ms |
| cells, 1600 placements | lint, impact | 75 ms, 1 s |
| any family, collector off | growth per doubling | at most 2.3x |

## Noise policy before enforcing anything

1. Run the harness only on `workflow_dispatch` and the weekly schedule, never
   on pull requests.
2. Compare ratios between sizes on the same run, not absolute times across runs.
3. Repeat at least 5 times and use the minimum. Treat a result as a regression
   only if the growth per doubling with the collector off exceeds 2.3x on two
   consecutive runs.
4. Keep the work-count tests as the pull request gate.
