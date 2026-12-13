# Diagnostic catalog

Catch `KinforgeError` at the application boundary. Existing message-only
exceptions still work and carry an empty diagnostic tuple. Use
`SchemaValidationError` for loading, `CompileError` for lowering and
`ExportError` for output. Compilation errors also support `except ValueError`.
Direct Pydantic validation continues to raise `ValidationError`. Some legacy
model and exporter checks still raise plain `ValueError`.

For structured errors, `error.diagnostics` holds immutable records,
`str(error)` renders one line per record and `error.to_json()` returns a JSON
array in the same order. Each record carries a code, severity, message,
pointer, related pointers and remedy. Absent related locations serialize as
`[]` and an absent remedy as `""`. Severity is `error` or `warning`.

JSON pointers follow RFC 6901. The empty string identifies the root. Encode
`~` as `~0` and `/` as `~1` in each segment. Indices start at zero.
Records sort lexicographically by encoded pointer, code, message, related
pointers, remedy and severity. Templates retain their source paths in
`/model` during v1 conversion. Per-placement errors point into `/instances`.
URDF diagnostics use XML locations such as `/robot/joint[3]/dynamics` and
`/robot/joint[3]/limit/@effort`, with one-based sibling indices.

## Codes

Codes retain their meanings. New codes may be added. Match codes and
pointers in tooling because human messages and remedies can change.

| Code | Meaning |
| --- | --- |
| KF101 | Input file could not be read or decoded |
| KF102 | Missing or unsupported version |
| KF103 | Input shape or field validation failed |
| KF104 | URDF element, attribute, joint type, or placement is outside the analysis subset |
| KF201 | A joint or frame references an unknown body |
| KF202 | A joint connects a body to itself |
| KF203 | An initial state references an unknown template joint |
| KF204 | Invalid local name or namespace segment |
| KF205 | Repeated template identity or assembly member |
| KF206 | An initial state references a joint outside the selected assembly |
| KF207 | An unqualified local name matches members of more than one instance |
| KF301 | A second placement repeats an instance name |
| KF302 | Placement references an unknown assembly at compile time |
| KF303 | Two placements produce the same qualified identity |
| KF304 | Unknown assembly member or joint endpoint outside its assembly |
| KF305 | Declared root is absent or has an incoming joint |
| KF306 | Declared root cannot reach every assembly member |
| KF307 | Expanded model violates a graph, root, attachment or value constraint |
| KF401 | SDF requires an explicit instance |

Reserve KF1xx for input, KF2xx for model references, KF3xx for compilation
and KF4xx for export. A failed validation phase can stop subsequent phases.

## CLI exit statuses

| Status | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Invalid model or export failure (diagnostics on stderr) |
| 2 | Usage error from argument parsing |
| 3 | Internal error: a single stderr line, or a traceback with `--debug` or `KINFORGE_DEBUG=1` |

`kinforge validate FILE --format json` prints only `KinforgeError.to_json()`
on stdout (`[]` when valid); logs always go to stderr.

## Examples

A missing child and an invalid frame attachment produce two separate
locations, even when the model lists joints first.

```text
error KF201 /model/frames/0/attached_to: frame 'tool0' attached_to 'unknown' not found in bodies. Use a declared body name.
error KF201 /model/joints/0/child: joint 'shoulder' child 'absent' not found in bodies. Use a declared body name.
```

A duplicate instance points back to its first declaration before expansion.

```text
error KF301 /instances/1/name: Duplicate instance name 'arm1' (see /instances/0/name). Give each placement a distinct name.
```

See [diagnostic tests](../tests/test_diagnostics.py) for JSON records,
escaping, stable ordering and CLI failures.
