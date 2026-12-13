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
| `joint_limits` | Joint name. Supply both expected bounds and optionally a `comparison` of `"contains"` (default) or `"equal"`. Tolerance defaults to zero and uses radians for revolute joints and metres for prismatic joints. Both authored bounds must exist. |
| `joint_state_source` | Joint name. The expected source is `"initial_joints"`. |

Pose assertions use world coordinates when `relative_to` is absent or null.
Set `relative_to` to a body or frame name to measure in its coordinates.
Names can be qualified or local. A local name that matches several instances
produces a KF207 diagnostic with the candidate names.

The frozen report preserves test order and records expected and actual values,
the tolerance, and a JSON pointer to the test. Configuration diagnostics point
to the offending selector or override. A mass test with missing authored
masses has status `unknown` and lists those bodies.

For the moved dual-arm fixture, examples of failing expectations are:

| Assertion | Expected | Actual | Tolerance | Basis |
| --- | --- | --- | --- | --- |
| Right marker position | (2, 0.4, 0) | (2.25, 0.4, 0) | 0.01 m | world |
| Right marker orientation | (0, 0, 0) | (0, 0, π/2) | 0.01 rad | world |
| Left arm mass | 6–6 kg | 7 kg | 0 kg | |
| Left shoulder limit equality | [−3, 3] | [−3.14, 3.14] | 0 rad | |
