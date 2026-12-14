# Schema migration

Use `kinforge.migrate.migrate` on a decoded JSON object, `migrate_text` on JSON text,
or `migrate_file` on a path. The command line is `kinforge migrate FILE`.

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
| any | the document's own version, named with `--to` or as the library target | Refused with `KF116` ("The document is already at schema version ..., so there is nothing to migrate") after the source has been validated and compiled. Nothing is written. On the command line, leaving `--to` out is a no-op instead (below). |

`migrate` copies the decoded object, retaining key order, explicit values, and
omitted fields. `migrate_text` and `migrate_file`, and so the command, go further:
the result is the input text with **only the top-level `"version"` value
rewritten**. Key order, indentation, line endings, and the spelling of every number
and string (`1.50`, `1e0`, `2.0E-1`) are the input's bytes, so a migration is a
one-line diff in review. If the text cannot be patched in place the migrated object
is written with two-space indentation instead. Only a top-level `version` is
touched; a `"version"` key inside a component reference or any other object is not.

```bash
kinforge migrate examples/simple_arm.json            # preview on stdout, report on stderr
kinforge migrate examples/simple_arm.json --out new.json
kinforge migrate examples/simple_arm.json --in-place
kinforge migrate examples/simple_arm.json --check    # exit 1 if a migration is needed, 0 if current
```

Without `--to` the target is `1.0`, and a file already at `1.0` or newer (`1.1` is the
newest) is **left alone**: the command prints "Nothing to migrate: FILE is already at
schema version X." (`[]` with `--format json`), writes nothing in any mode (so `--out`
creates no file) and exits 0, after checking that the file loads and compiles. That is
what a CI job wants from `--check`: exit 0 means the file is current, exit 1 means a
migration is needed, and a file that does not load or compile is reported as itself.

Only an **explicit** `--to X` where X is the version the file already has is refused:
`KF116`, exit status 1, nothing written, in every mode. Downgrades and unknown targets
are `KF105`. The Python functions (`migrate`, `migrate_text`, `migrate_file`) have no
default to fall back on, so a same-version target is always `KF116` there.

Both versions must pass their runtime loader and compiler for a forward
migration. The conversion also checks authored fields and compiled semantics.
An invalid source raises the original validation or compilation error, even if
the target version checks that defect at a different stage. Unknown source
versions raise `KF102`. Unsupported targets, including downgrades such as `1.1` to `1.0`, raise
`KF105`. See [Diagnostics](diagnostics.md) for structured errors.
