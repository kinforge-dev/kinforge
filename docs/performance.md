# Performance

Measured with `benchmarks/analysis.py` (review and analysis stages) and
`benchmarks/run.py` (the compile and export pipeline, see
[Scaling harness](#scaling-harness)). This page records numbers, what they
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

## Scaling harness

```bash
python -m benchmarks.run --family chain --sizes 1000,2000,4000 --repeat 5 --out results.jsonl
python -m benchmarks.run --family all --repeat 5 --timeout 600 --max-rss-mib 4096 --out results.jsonl
python -m benchmarks.run --family all --sizes 500,1000,2000,4000 --no-gc --out results.jsonl
pip install 'kinforge[bench]' && python -m benchmarks.plot results.jsonl --out-dir charts
```

`benchmarks/families.py` has seeded generators; each returns a schema 1.0
document, and the same size and seed give the same bytes.

| Family | What it is | Dense by design |
| --- | --- | --- |
| `chain(n)` | one assembly, a serial chain of n revolute joints | no |
| `wide_tree(n, fanout)` | one assembly, a balanced tree, bodies 0.3 m apart | no |
| `repeated_cells(k)` | `examples/warehouse_world.json` with k carts on a grid | no |
| `dense_scene(n, seed)` | n one-box instances scattered so neighbours overlap | yes |

Each (family, size) runs in a fresh subprocess. Its first pass times the stages
in pipeline order, each on the output of the one before (cold, nothing warmed);
the same process then repeats every stage `--repeat` times (warm) and runs each
once more under `tracemalloc` for the peak allocation. Stages: `read_object`,
`load_document`, `compile` (`compile_v1`), `validate` (`CompiledModel.validate`),
`forward_kinematics`, `render_sdf`, `render_urdf` (the first instance) and
`broad_phase` (`analysis.world_bounds`). The review and analysis stages stay in
`benchmarks/analysis.py`.

Each line of `results.jsonl` is one run (`format: kinforge.bench/1`):

| Field | Meaning |
| --- | --- |
| `family`, `size`, `seed`, `repeat`, `gc`, `sparse` | the input and how it was run |
| `env` | platform, machine, CPU count, Python, versions of kinforge, pydantic and defusedxml, git commit |
| `counts` | `bodies`, `joints`, `frames`, `instances`, `emitted_links` (SDF), `urdf_links`, `sdf_bytes`, `candidate_pairs` |
| `entities` | bodies + joints + frames: the x axis of the charts |
| `stages.<name>` | `cold_s`, `median_s`, `min_s`, `max_s`, `runs`, `peak_mib` (tracemalloc), `validate_calls` |
| `max_rss_mib` | peak resident size of the process |
| `censored`, `limit` | `true` and `{"kind": "timeout" or "memory", "value", "unit"}` when the run hit `--timeout` or `--max-rss-mib`; the run then has no `counts`, `stages` or `entities` (they are `null`), so it cannot be mistaken for a zero |

The memory ceiling is a watchdog in the child that stops it when its peak RSS
passes the limit, so it works the same on Linux and macOS. The baseline file
[`benchmarks/baseline/macos-arm64-python3.12.jsonl`](../benchmarks/baseline/macos-arm64-python3.12.jsonl)
holds all of the runs below, and two censored runs (chain at 8000 with a 0.5 s
timeout and with a 100 MiB ceiling) as examples of the record.

### Baseline

Python 3.12.4, Apple Silicon (11 cores), macOS, one run of the harness with 5
warm repeats per stage, other jobs running (load average about 4). Commit
4c0859a plus this change. Growth per doubling of the size, median of 5, with the
cyclic collector off (a linear stage shows 2.0x); the collector adds the usual
1.5 to 2.9x noise on the compile and load stages, as in the analysis results above.

| Family, largest size | Stage | Time at largest size (collector on) | Peak allocation | Growth per doubling, collector off |
| --- | --- | --- | --- | --- |
| chain, 4000 joints | compile | 155 ms | 26.8 MiB | 1.97 to 2.04x |
| | forward_kinematics | 64 ms | 3.8 MiB | 1.96 to 2.04x |
| | render_sdf | 206 ms | 28.7 MiB | 1.99 to 2.03x |
| | render_urdf | 501 ms | 42.3 MiB | 1.99 to 2.02x |
| | broad_phase | 81 ms | 6.0 MiB | 1.98 to 2.06x |
| repeated_cells, 4000 carts | compile | 109 ms | 18.1 MiB | 1.98 to 2.11x |
| | forward_kinematics | 129 ms | 8.9 MiB | 1.99 to 2.05x |
| | render_sdf | 548 ms | 68.4 MiB | 1.97 to 2.03x |
| | render_urdf | 261 ms | 7.3 MiB | 2.02 to 2.05x |
| | broad_phase | 450 ms | 15.6 MiB | **2.36 to 2.57x** |
| wide_tree, 4000 joints | every stage but `broad_phase` | within 25% of the chain | same as the chain | 1.97 to 2.08x |
| dense_scene, 1600 boxes | broad_phase | 187 ms | 5.2 MiB | **3.0 to 3.1x** (candidate pairs grow 2.1x) |

Process peak RSS at the largest sizes: chain 166 MiB, wide_tree 162 MiB,
repeated_cells 225 MiB, dense_scene 63 MiB.

![Median warm time per stage](performance/scaling-time.png)

![Peak memory per stage and per process](performance/scaling-memory.png)

What the numbers say:

- **Compile, FK, parse and both exporters are linear** (about 2.0x per
  doubling with the collector off) on every sparse family, and the SDF has
  exactly one link per body and attached frame: 3 per cart, 1 per chain body
  (`counts.emitted_links`, and `tests/test_scaling.py`). The quadratic
  `_check_members` of #60 stays fixed (#102).
- **`render_urdf` is the most expensive stage on a chain** (501 ms against 206 ms
  for SDF at 4000 joints) but is linear.
- **`broad_phase` is the only stage that is not linear**, and for two different
  reasons. On `dense_scene` its candidate pairs grow with the input (586 at 100
  boxes, 12,562 at 1600), by design, and time grows 3.0x per doubling while the
  pairs grow 2.1x, so the sweep itself costs more than the output. On
  `repeated_cells` the pair count is constant (127) and time still grows 2.4 to
  2.6x: the sweep runs along one axis and keeps every box whose interval reaches
  the next one, so a square grid of carts keeps about the square root of k boxes
  active per step. That is a cost of the one-axis sweep in
  `analysis/bounds.py:candidate_pairs`, not of the model, and it is not changed
  here.
- **`validate` runs 5 times per pass through the pipeline** (`compile`, `forward_kinematics`,
  `render_sdf`, `render_urdf` and `broad_phase` each call it once;
  `validate_calls` records it per stage). One call costs 7.8 ms on the 4000-joint
  chain and 20.6 ms on 4000 carts, 4 to 7% of the pipeline, so validating once
  per pipeline would save little; it was left as it is.
- **Memory** per stage grows linearly with entities. The heaviest is the SDF
  export at 68 MiB for 4000 carts (12,003 links, a 5.0 MB file).

## Noise policy before enforcing anything

1. Run the harness only on `workflow_dispatch` and the weekly schedule (the
   `Scaling benchmark` job), never on pull requests.
2. Compare ratios between sizes on the same run, not absolute times across runs.
3. Repeat at least 5 times and use the minimum. Treat a result as a regression
   only if the growth per doubling with the collector off exceeds 2.3x on two
   consecutive runs.
4. Keep the work-count tests as the pull request gate.
