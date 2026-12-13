# Schema migration

Use `kinforge.migrate.migrate` on a decoded JSON object.

```python
import json
from pathlib import Path

from kinforge.migrate import migrate

source = json.loads(Path("examples/simple_arm.json").read_text(encoding="utf-8"))
document, changes = migrate(source)  # target defaults to "1.0"; pass "1.1" for 1.1
for change in changes:
    print(change.pointer, change.before, change.after)
```

| Source | Target | Field changes |
| --- | --- | --- |
| `0.1` | `1.0` | Replace `/version` with `"1.0"`. Units, geometry, joint limits, and poses keep their meanings. Version 1.0 defaults to an empty initial joint state. |
| `1.0` | `1.1` | Replace `/version` with `"1.1"`. Version 1.1 only adds optional fields, so every 1.0 document keeps its meaning. |
| `0.1` | `1.1` | Replace `/version` with `"1.1"` in one step. |
| `1.0` | `1.0` | Return an equal copy and an empty report after validating and compiling the source. Authored initial joint state is preserved. |

The function copies the decoded object, retaining key order, explicit values,
and omitted fields. The caller handles file I/O and any preservation of
whitespace or numeric spelling in the original JSON text.

Both versions must pass their runtime loader and compiler for a forward
migration. The conversion also checks authored fields and compiled semantics.
An invalid source raises the original validation or compilation error, even if
the target version checks that defect at a different stage. Unknown source
versions raise `KF102`. Unsupported targets, including downgrades such as `1.1` to `1.0`, raise
`KF105`. See [Diagnostics](diagnostics.md) for structured errors.
