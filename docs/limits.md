# Resource limits

Kinforge reads and compiles input that may be large, hostile or just wrong. Every
bound below is checked as early as it can be, before the expensive work, and a
breach is a diagnostic with a code, never a traceback, a partial output file or a
staging directory.

The defaults live in `kinforge.limits.Limits`. Pass your own to
`kinforge.load(path_or_mapping, limits=...)`, `kinforge.loads(text, limits=...)`,
`kinforge.compile(document, limits=...)` and `kinforge.build(source, limits=...)`
(or `load_document`, `read_object`, `compile_v0` and `compile_v1`) when you know
your inputs. `Limits()` is the default; every field is a positive integer.

The number of diagnostics one error keeps is the constant `kinforge.errors.MAX_DIAGNOSTICS`
(100), not a `Limits` field, because errors are built far from any caller's limits.

| Field | Default | What is counted | Checked | Code |
| --- | --- | --- | --- | --- |
| `max_input_bytes` | 16 MiB | Size of one JSON file, the document and each component file | From `stat`, before the file is read | `KF101` |
| `max_depth` | 64 | Nesting of objects and arrays | A linear scan of the text, before `json.loads` | `KF101` |
| `max_int_digits` | 4300 | Digits of one integer literal | While parsing, before the integer is built | `KF101` |
| `max_array_items` | 100 000 | Items in one array, at the pointer of that array | After parsing | `KF101` |
| `max_instances` | 10 000 | Placements, after `repeat` and components have expanded | Before any placement is instantiated | `KF313` |
| `max_instances` | 10 000 | `<include>` elements in one SDF read (external models, `kinforge diff` on SDF), nested ones included; a file is parsed once however often it is included | While reading | `KF117` |
| `max_total_bytes` | 64 MiB | Bytes of distinct SDF files read for one document | While reading | `KF117` |
| `max_entities` | 1 000 000 | Bodies, joints and frames the placements would create | Before any placement is instantiated | `KF313` |

A limit is the largest accepted value: a file of exactly `max_input_bytes` loads,
one byte more fails. `tests/test_limits.py` checks each bound at its value and one
past it.

## What an error looks like

```
$ kinforge build model.json --out model.sdf
error KF101 <root>: Failed to read JSON from model.json: nesting depth exceeds maximum (64)
```

`KF101` names the file in its message. It sits at `<root>` for a file-level
problem (size, encoding, syntax, depth, digits) and at the array's pointer for
`max_array_items`. Component files are named by their path.

```
error KF313 /instances: the document places 10001 instances, more than the maximum (10000). Split the model, or pass larger kinforge.limits.Limits if the input is trusted.
```

When an input has more faults than that (100), the first 100 (in sorted
order) are kept and one last record says how many were left out. `to_json()` has
the same shape, with that record at the end. Wrapping an already capped error keeps one
record and adds up the omitted counts:

```
error KF100 <root>: 899 more diagnostics omitted; the first 100 are shown. Fix these and run the command again.
```

## Not covered

- `repeat` has its own bounds, which apply earlier: a count of 1 to 1024 and at
  most 100 000 generated members (`KF308`, see [components](design/components.md)).
  The `max_instances` and `max_entities` budgets apply to the result.
- `max_array_items` is checked after parsing, so it is not a streaming guard: the
  memory it can use is bounded by `max_input_bytes`. It is per array; the whole
  document is bounded by `max_input_bytes`.
- The entity check is linear in assemblies plus placements. Building the model
  still scans the frame templates once per placement, so compile time for very
  many frames and placements is not yet bounded by this check.
- Mesh files have their own size and triangle limits (`KF101`, see the `forge`
  command).
- The command line has no flags for these limits; use the Python API.
