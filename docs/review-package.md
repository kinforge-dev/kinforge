# Review package layout

`kinforge/review/` is a library package for offline review of authored
models. It has four modules, added by separate changes:

| Module | Issue | Role |
| --- | --- | --- |
| `query.py` | #24 | Resolve names and poses at selected joint states |
| `diff.py` | #25 | Typed semantic diff of two authored files |
| `impact.py` | #26 | Downstream effects of a change set |
| `report.py` | #27 | Render results for people and for the CLI |

`__init__.py` is empty. Callers import from the module they need, so the
package has no import side effects and no module has to load the others.

## Dependency direction

```text
cli  ->  review  ->  compiler  ->  model
                 ->  parser    ->  model
                 ->  errors, utils
```

`review` may import `compiler`, `model`, `parser`, `errors` and `utils`.
Nothing under `review` imports `cli`, and nothing outside `cli` imports
`review`. Within the package, `impact.py` and `report.py` may import
`diff.py` and `query.py`; `diff.py` and `query.py` do not import each other
or the later modules. The CLI owns argument parsing, exit statuses and
printing. `review` raises `KinforgeError` subclasses and returns values.

The package is type-checked under the strict mypy configuration, listed in
`[tool.mypy] files`.

## Result records

Results are frozen dataclasses with tuple fields, so they are hashable,
safe to share and cheap to compare in tests. Collections are sorted before
they are stored, never at render time. Each record carries typed values
(floats, strings, tuples), not formatted text.

`diff.py` follows these rules:

- `compare(base, head, tolerance)` loads and compiles both files. A failure
  raises `ComparisonInputError`, which records `side` (`base` or `head`)
  and keeps the original diagnostics.
- It compares the validated documents, not the flattened `CompiledModel`,
  because only the document keeps template identity and source indices.
- Entities are keyed by `(kind, name)`, never by list position. A rename is
  one removal and one addition. Assembly member lists compare as sets.
- A `Change` has `kind`, `identity`, `op` (`add`, `remove`, `change`),
  `field`, `before`, `after`, `unit`, `base_pointer` and `head_pointer`.
  Records are sorted by kind, identity, field, then op.
- Translations and vectors produce one record per component, for example
  `pose/xyz/0` at `/instances/1/pose/xyz/0`. An orientation produces one
  `pose/rpy` record holding both RPY triples.
- A pointer names the deepest authored location. When a field is omitted on
  one side, that side points at the nearest authored parent, for example
  `/model/bodies/0` for a removed `mass`. Added and removed entities fill
  only the pointer of the side that has them.

## JSON conventions

- Output is `json.dumps(..., sort_keys=True, indent=2)` plus a newline.
- The top-level `format` field is versioned, for example `kinforge.diff/1`.
  A change to field names or meaning bumps it.
- Units are declared once, in a top-level `units` map from the short symbol
  (`m`, `rad`, `kg`) to its name. Records carry only the symbol, and `null`
  for fields with no unit. SI units are the only ones used.
- The tolerances used are echoed in a `tolerance` object so a stored result
  can be reproduced.
- Signed zero is normalized: `-0.0` is written as `0.0`.
- No paths, timestamps or machine details appear in the output, so equal
  inputs give byte-identical output.
