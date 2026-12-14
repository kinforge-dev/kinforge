# Model assertions

An assertion suite is a JSON file using version `"1.0"` and the units
`{"length": "m", "angle": "rad", "mass": "kg"}`. The `model` path is
relative to the suite. The bundled [JSON Schema](../kinforge/schema/test-v1.json)
describes its structure. The loader also checks test names, units, range order
and other constraints and reports invalid fields as KF103 diagnostics.
To regenerate the schema after changing the validation models, run
`python -m kinforge.assertions.generate_schema` from the repository root.

Save this example as `examples/dual_arm.tests.json` to check the right
marker in the dual-arm workcell.

```json
{
  "version": "1.0",
  "model": "dual_arm.json",
  "units": {"length": "m", "angle": "rad", "mass": "kg"},
  "tests": [
    {
      "name": "Right marker in world",
      "assertion": "pose",
      "subject": "right/marker",
      "expected": {"xyz": [2, 0.4, 0], "rpy": [0, 0, 1.5707963267948966]},
      "tolerance": {"length": 0.000000001, "angle": 0.000000001}
    }
  ]
}
```

From the repository root, load the suite, compile the referenced model and
evaluate the assertions.

```python
from pathlib import Path

from kinforge.assertions import evaluate_assertions, load_assertions
from kinforge.compiler.compiler_v0 import compile_v0
from kinforge.compiler.compiler_v1 import compile_v1
from kinforge.parser.loader import load_document
from kinforge.parser.models_v1 import DocumentV1

path = Path("examples/dual_arm.tests.json")
suite = load_assertions(path)
doc = load_document(path.parent / suite.model)
model = compile_v1(doc) if isinstance(doc, DocumentV1) else compile_v0(doc)
print(evaluate_assertions(model, suite).to_json())
```

Each test has a unique `name` and an optional `state`, which defaults to
`"default"` and uses the authored initial joint values. Use `"zero"` to
start with zero joint positions. Define additional states in the top-level
`states` object. Each state can choose a base `mode` and supply
`overrides` keyed first by instance name and then by local joint name. For
example, `"states": {"parked": {"mode": "zero", "overrides": {"right":
{"shoulder": 0.2}}}}` defines the state `"parked"`.

| Assertion | Subject and expectation |
| --- | --- |
| `pose` | Body or frame name. Supply expected `xyz` and fixed-axis `rpy` triples and separate `length` and `angle` tolerances. |
| `frame_position` | Body or frame name. Supply an expected `[x, y, z]` and a Euclidean distance tolerance. |
| `frame_orientation` | Body or frame name. Supply expected `[roll, pitch, yaw]` and a tolerance for the smallest relative rotation angle. |
| `mass_total` | An object with one or both of `bodies` and `instances` lists. Supply an inclusive `{"lower": ..., "upper": ...}` range and an optional tolerance in kilograms. Each selected body counts once. |
| `clearance` | An object with two non-empty lists of placements, `a` and `b`, that share no instance. `expected` is the smallest allowed gap in metres and `tolerance` an optional slack. The gap is the exact narrow-phase distance between the collision (else visual) primitives of the two groups at the named state; touching is a gap of zero. See below. |
| `min_clearance` | An optional `subject` with `instances` (placements to watch; empty or absent: every placement) and `allowed_pairs` (`{"a": body, "b": body, "reason": text}`, the reason mandatory). `expected` is the smallest allowed gap in metres and `tolerance` an optional slack. Every pair of collision (else visual) primitives with a body in the selected placements is measured, except jointed neighbours, rigid groups and the allowed pairs. See below. |
| `collision_free` | The same `subject`; no `expected` (it is zero). Fails when a pair penetrates; touching is free. |
| `joint_limits` | Joint name. Supply both expected bounds and optionally a `comparison` of `"contains"` (default) or `"equal"`. Tolerance defaults to zero and uses radians for revolute joints and metres for prismatic joints. Both authored bounds must exist. |
| `joint_state_source` | Joint name. The expected source is `"initial_joints"`. |

### Clearance

```json
{
  "name": "Outfeed clears the south arm",
  "assertion": "clearance",
  "subject": {"a": ["outfeed"], "b": ["arm_b"]},
  "expected": 0.2
}
```

The outcome's `actual` is the smallest gap found between the two groups, or `null` when
no pair lies within one metre beyond the requirement. A failing outcome lists, in `details`
(also in the text and JUnit messages), the closest pairs with their distance and shortfall,
the placements to edit (JSON pointers into the authored document) and the smallest repair,
for example `arm_b/pedestal and outfeed/frame are 0.1500 m apart, 0.0500 m short of
0.2000 m; placements /instances/6 and /instances/3` and `smallest repair: move outfeed/frame
by (0.0, 0.05, 0.0) m (edit /instances/3)`. A mesh, a scaled primitive or a body with no
geometry in either group makes an otherwise passing result `unknown` (it lists the bodies), as
a missing mass does for `mass_total`. Pairs of one rigid group, jointed neighbours and an
instance's own links are never compared (the groups must differ). The answer describes the
named configuration only, not the motion between configurations.

### Whole-scene clearance

`min_clearance` and `collision_free` check every pair in scope instead of two named
groups, with an explicit, reasoned list of pairs allowed to be closer:

```json
{
  "name": "Nothing penetrates but the bin in its slot",
  "assertion": "collision_free",
  "subject": {"allowed_pairs": [
    {"a": "cell/shelf", "b": "bin/body", "reason": "the bin sits in the slot"}
  ]}
}
```

A pair is in scope when at least one of its bodies belongs to a selected placement. An
allowed pair is not measured, and nothing else is excused. The outcome, details, repair and
`unknown` rules are those of `clearance`: the smallest measured gap is `actual` (or `null`
when nothing lies within one metre beyond the requirement), and a mesh, a scaled primitive
or a body without geometry in scope makes an otherwise passing result `unknown`. Both kinds
describe the named configuration only: they say "single configuration" and make no claim
about motion between configurations. A body name in `allowed_pairs` that does not exist is
an error at its pointer.

Pose assertions use world coordinates when `relative_to` is absent or null.
Set `relative_to` to a body or frame name to measure in its coordinates.
Names can be qualified or local. A local name that matches several instances
produces a KF207 diagnostic with the candidate names.

The frozen report preserves test order and records expected and actual values,
the tolerance, and a JSON pointer to the test. Configuration diagnostics point
to the offending selector or override. A mass test with missing authored
masses has status `unknown` and lists those bodies. A body's authored mass is its
`mass`, or its `inertial.mass` when it states no `mass`.

For the moved dual-arm fixture, examples of failing expectations are:

| Assertion | Expected | Actual | Tolerance | Basis |
| --- | --- | --- | --- | --- |
| Right marker position | (2, 0.4, 0) | (2.25, 0.4, 0) | 0.01 m | world |
| Right marker orientation | (0, 0, 0) | (0, 0, π/2) | 0.01 rad | world |
| Left arm mass | 6–6 kg | 7 kg | 0 kg | |
| Left shoulder limit equality | [−3, 3] | [−3.14, 3.14] | 0 rad | |

## Running suites from the command line

```bash
kinforge test SUITE... [-k PATTERN] [--format text|json] [--junit PATH] [--json PATH]
                       [--allow-unknown] [--allow-empty]
```

`SUITE` is a suite file, or a directory searched for `*.tests.json`. Each suite
compiles the model named in its `model` field, relative to the suite; a model
shared by several suites is compiled once and never modified. Suites run in
sorted path order and tests in name order, so the output is byte-stable. `-k`
keeps the tests whose name contains PATTERN (ignoring case), or matches it when
it contains `*`, `?` or `[`. Results go to stdout in the chosen format; logs go
to stderr. `--junit` and `--json` also write a report file, even when
assertions fail, and create missing parent directories.

| Status | Meaning |
| --- | --- |
| 0 | Every collected test passed (an unknown outcome counts as skipped with `--allow-unknown`) |
| 1 | A suite or its model is invalid, or an assertion could not be evaluated (diagnostics with pointers are in the report); this wins over 5 |
| 2 | Usage error |
| 3 | Internal error |
| 5 | At least one assertion failed, or was unknown without `--allow-unknown` |
| 6 | No test was collected: the report says `0 tests collected`. Pass `--allow-empty` to exit 0 |

The JSON report follows [`test-report-v1.json`](../kinforge/schema/test-report-v1.json).
In the JUnit XML a failed assertion is a `<failure>` (measured and expected
values, tolerance, subject, owner instances and basis in `message`), an error is
an `<error>`, an allowed unknown is a `<skipped>`, and an invalid suite is one
`<error>` testcase named `suite input`.

### GitHub Actions

```yaml
- run: pip install kinforge
- run: kinforge test tests/model --junit model-tests.xml
- if: always()
  uses: actions/upload-artifact@v4
  with:
    name: model-tests
    path: model-tests.xml
```

Write the report outside the directory that pytest uploads as `reports/`, so
that the two JUnit files do not overwrite each other.
