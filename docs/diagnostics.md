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
A pointer into a component file (schema 1.1) is written
`<path relative to the document>#<RFC 6901 pointer>`, for example
`parts/conveyor.component.json#/parameters/length`; pointers into the document
itself are unchanged. URDF diagnostics use XML locations such as `/robot/joint[3]/dynamics` and
`/robot/joint[3]/limit/@effort`, with one-based sibling indices.

## Codes

Codes retain their meanings. New codes may be added. Match codes and
pointers in tooling because human messages and remedies can change.

| Code | Meaning |
| --- | --- |
| KF100 | An error had more diagnostics than the cap; one final record counts the omitted ones |
| KF101 | Input file could not be read or decoded, or exceeds a [limit](limits.md) |
| KF102 | Missing or unsupported version |
| KF103 | Input shape or field validation failed |
| KF104 | URDF element, attribute, joint type, or placement is outside the analysis subset |
| KF105 | Unsupported migration target or unexpected change to model semantics during migration |
| KF106 | Mesh or external model path could not be resolved or the local file is missing or unreadable |
| KF107 | Mesh or external model path escapes the input directory |
| KF108 | Absolute mesh or external model path is non-relocatable |
| KF109 | Mesh or external model URI requires an external resolver or has an unsupported form (a remote, Fuel or `package://` URI) |

| KF110 | A lint configuration setting is invalid, such as an unknown rule code or a suppression without a reason |
| KF111 | A lock file is missing, unreadable or malformed |
| KF112 | A document, component file or mesh differs from the lock file (`kinforge build --frozen`) |
| KF113 | `kinforge forge`: the mesh is not a closed solid (open, non-manifold, zero volume or an integrated inertia that is not physical), so its bounding box stands in for it in the mass properties (warning) |
| KF114 | `kinforge forge`: the mesh's triangles are wound inward, and the sign of its volume was corrected (warning) |
| KF115 | `kinforge forge`: no `--mass` or `--density` was given, so the mass is approximate (a density of 1000 kg/m³) (warning) |
| KF116 | A migration was requested to the schema version the document already has (an explicit `kinforge migrate --to`, or the Python target), so there is nothing to migrate |
| KF117 | An `external_models` SDF file is not one readable model: not XML, a DTD or entity, a world file, several models, no model name, too many elements or levels, over the size limit, or more `<include>`s or total bytes than the [limits](limits.md) allow (the include chain is in the message); or a declared anchor is not a link, frame or joint of the model |
| KF118 | An external SDF model's `<include>` chain loops or nests deeper than 8 files; the message lists the chain |
| KF119 | `kinforge diff` on SDF files: an `<include>` was not read (missing, remote, outside the file's directory or unreadable), so the comparison is partial |
| KF120 | A component package or archive is malformed or unsafe: a bad manifest, an escaping, duplicate or non-regular member, too many files or bytes, a link in the source directory, or a destination that is not empty |
| KF121 | A component archive's digest, or a member's, differs from the manifest or the release record, or a member is missing or unlisted; the message names the file with both digests |
| KF122 | An unpacked component package's fixture suite did not pass |
| KF201 | A joint or frame references an unknown body |
| KF202 | A joint connects a body to itself |
| KF203 | An initial state references an unknown template joint |
| KF204 | Invalid local name or namespace segment, or a name ending in the reserved suffix `__fixed` |
| KF205 | Repeated template identity or assembly member |
| KF206 | An initial state references a joint outside the selected assembly |
| KF207 | An unqualified local name matches members of more than one instance |
| KF208 | An inspection query names an unknown member or sets an invalid joint state |
| KF209 | A component placement or declaration is invalid: both or neither of `assembly` and `component`, `parameters` with an assembly, an undeclared or malformed `name@version`, or a duplicate declaration |
| KF210 | A component file is missing or not a file, or components are declared and the document's directory is unknown |
| KF211 | A component path is absolute, uses a scheme or backslash, escapes the document's directory, or the file's name or version differs from the pin |
| KF212 | A placement sets a parameter the component does not declare |
| KF213 | A parameter value has the wrong type (a fractional integer, a boolean or string for a number, a number for a boolean) |
| KF214 | A parameter value or default is outside its declared bounds |
| KF215 | A required parameter has no value and no default |
| KF216 | A parameter declaration or a `{"param": ...}` reference is invalid: unit, bounds or type of a declaration, an undeclared parameter, a wrong kind for the position, or a malformed `scale` or `offset`; a malformed or ill-typed expression or constraint, or a parameter of a type other than length, angle, integer, mass, density or boolean |
| KF217 | A component expression divides by zero or is not finite for the bound values (reported at the expression, with the values) |
| KF218 | A component constraint fails for the bound values (reported at the constraint, with both sides and the values) |
| KF301 | A second placement repeats an instance name |
| KF302 | Placement references an unknown assembly at compile time |
| KF303 | Two placements produce the same qualified identity |
| KF304 | Unknown assembly member or joint endpoint outside its assembly |
| KF305 | Declared root is absent or has an incoming joint |
| KF306 | Declared root cannot reach every assembly member |
| KF307 | Expanded model violates a graph, root, attachment or value constraint |
| KF308 | A `repeat` count is not an integer from 1 to 1024, or the placements would generate more than 100000 bodies (or one component more than 100000 members); reported at the `count` before anything is generated |
| KF309 | A placement has `attach` together with `pose` or `repeat` |
| KF310 | An `attach` parent is not `<instance>/<port or frame>` of an existing placement, or a port or frame name does not exist, or the mated pose overflows to a non-finite number (at `attach/mate`) |
| KF311 | Attachments form a cycle (the message lists the instances) |
| KF312 | `inertial` asks for a derived tensor (`from`) the body cannot give: no geometry in that role, a mesh, a scaled primitive, missing dimensions or a non-positive mass |
| KF313 | The placements exceed the instance or entity budget (see [limits](limits.md)) |
| KF401 | SDF requires an explicit instance |
| KF402 | URDF merges several instances into one robot (an error from `render_urdf` and `kinforge build` until `--instance` selects one) |
| KF403 | URDF drops an instance pose |
| KF404 | URDF cannot hold several root bodies in one tree |
| KF405 | Initial joint positions are written only to a sidecar file |
| KF406 | A frame is lowered to a link and a fixed joint |
| KF407 | A body without mass gets a target default |
| KF408 | Retired: both exporters now place geometry by the same rule, so nothing reports it. The code is not reused |
| KF409 | URDF writes effort and velocity defaults the source lacks |
| KF410 | URDF has no limit element for a joint without limits |
| KF411 | A mesh URI uses a scheme the target does not resolve |
| KF412 | The instance selected for URDF export is unknown |
| KF413 | URDF drops a static instance's static flag (warning) |
| KF414 | A body has a mass but no inertia tensor: SDF writes the mass alone; URDF derives an approximate uniform-density tensor from its single primitive geometry, or writes no inertial element (and drops the mass) when it has none |
| KF415 | An external SDF model is placed as an `<include>` and its content is not inspected (SDF); URDF leaves it out |

Reserve KF1xx for input, KF2xx for model references, KF3xx for compilation
and KF4xx for export. KF209 to KF218 are the component codes (declaration, loading, binding,
references, expressions and constraints). A failed validation phase can stop subsequent phases.

KF401 to KF411 and KF413 to KF415 come from `kinforge.exporters.capabilities.preflight`. They are
warnings, or errors where the target cannot represent the feature at all. The
exporters log them and do not change their output. `CAPABILITIES` in that
module lists every feature and target with its mapping.

`KF101` covers pre-schema input and JSON decoding failures at `<root>`, and
its message names the file: missing or unreadable files, inputs larger than
16 MiB, non-UTF-8 byte sequences, UTF-8/UTF-16/UTF-32 byte-order marks (save as
UTF-8 without BOM), malformed JSON syntax, container nesting deeper than 64
levels, integer literals over 4,300 digits, and arrays of more than 100,000
items (at that array's pointer). The bounds are in `kinforge.limits.Limits`
and documented in [limits](limits.md).

`KF103` covers structural and field-level failures: non-object root values
(`[]`, `null`, scalars), duplicate object keys (one diagnostic per repeated key, at the
JSON pointer of that key, for example `/model/bodies/0/mass`; the message gives the line
and column of the repeat and of the first occurrence, and the last value wins as far as
`json` is concerned, so the document is refused), and schema or field
constraints including non-finite numbers (`NaN`, `Infinity`, `-Infinity`,
`1e400`).

## Library lint rules

`kinforge.lint.run_rules(model, config)` evaluates a compiled model and
returns a report with an evaluated rule count and sorted diagnostic findings.
The `KFL5xx` range is its own namespace for optional lint findings. It is
separate from `KF1xx` to `KF4xx` on purpose: those codes are errors that no
configuration can suppress, while `KFL` findings are advisories that a
configuration can disable, re-grade or suppress. Match both families with
`KF[L]?\d{3}`.

| Code | Default severity | Meaning |
| --- | --- | --- |
| KFL500 | Warning | A scoped suppression matched no finding |
| KFL501 | Warning | A body has no explicit mass |
| KFL502 | Warning | A movable joint has neither a lower nor an upper position limit |
| KFL503 | Warning | A joint axis has a norm that differs from 1 by more than the relative tolerance of 1e-6 |
| KFL504 | Warning | A body has no collision geometry |
| KFL505 | Error | The child of a movable joint has zero mass |
| KFL506 | Warning | A frame and a body in the same namespace differ only in case |
| KFL507 | Warning | Mass over the collision (else visual) primitive volume gives a density outside `min_density` to `max_density`, default 50 to 25000 kg/m3. Meshes and massless bodies are skipped |
| KFL508 | Warning | A box, sphere or cylinder has a scale other than (1, 1, 1); both exporters ignore it |
| KFL509 | Warning | A mesh scale has a zero or negative component |
| KFL510 | Warning | Visual and collision primitives on one body differ in axis-aligned extent by more than `max_extent_ratio`, default 1.5. Meshes are skipped because their bounds are unavailable |
| KFL511 | Warning | A box, sphere or cylinder has an extent along a link axis below `min_dimension` (default 0.001 m) or above `max_dimension` (default 50 m), for example millimetres written as metres. Meshes are skipped |
| KFL512 | Warning | A visual or collision mesh has no measurable bounds because Kinforge does not read mesh files: the density, extent, dimension and centre-offset checks cannot run on it |
| KFL513 | Warning | A body with mass has no authored `inertial` (schema 1.1). **Off by default**: most documents carry mass alone, so enable it with `{"rules": {"KFL513": {"enabled": true}}}` |
| KFL514 | Warning | A placement mated with `attach` hangs from a port that lies below a movable joint: it is positioned once at the initial state and does not follow that joint (see [transforms](transforms.md#mating-placements-by-named-ports)) |
| KFL515 | Warning | The distance between visual and collision primitive centres in the body frame exceeds `max_center_offset` in metres (default 0.1 m). The warning reports the distance in mm. |

KFL515 uses each explicit geometry origin as the centre when present. Otherwise
it uses the same default as the exporters: a cylinder's centre is half its
length along +Z, and boxes and spheres are centred on the body origin. A
rotation about the centre leaves the offset unchanged. Mesh bounds are
unavailable, so KFL515 compares only primitive pairs.

KFL500 to KFL512, KFL514 and KFL515 are enabled by default. KFL513 is opt-in.
KFL507, KFL510, KFL511 and KFL515 take numeric `options` (for example
`{"rules": {"KFL515": {"options": {"max_center_offset": 0.15}}}}`).
Unknown or invalid options raise `KF110`. Use a scoped suppression with a
`reason` for intentional simplified collision proxies. A caller can pass an already parsed
mapping, such as the contents of this TOML table.

```toml
[tool.kinforge.lint.rules.KFL501]
severity = "error"

[tool.kinforge.lint.rules.KFL504]
enabled = false

[[tool.kinforge.lint.suppressions]]
code = "KFL501"
selector = "left/base"
reason = "This placement uses the SDF default mass."
```

Run it from the command line with `kinforge lint FILE [--config FILE]
[--format text|json] [--warnings-as-errors]`. The config file is the same
mapping as JSON:

```json
{
  "rules": {
    "KFL501": {"severity": "error"},
    "KFL504": {"enabled": false},
    "KFL507": {"options": {"min_density": 100, "max_density": 9000}}
  },
  "suppressions": [
    {"code": "KFL501", "selector": "left_arm", "reason": "Uses the SDF default mass"}
  ]
}
```

JSON output is `{"version": 1, "rules_evaluated": N, "findings": [...]}`, with
findings in `Diagnostic` order. Exit 0 means no error-severity finding (or no
finding at all with `--warnings-as-errors`), 1 means a remaining error or an
invalid model or configuration (`KF110` for unknown rules and bad settings),
2 a usage error and 3 an internal error. Compilation runs first, so
`KF1xx` to `KF4xx` errors fail the command whatever the configuration says.

Every suppression needs all three keys (`code`, `selector`, `reason`), and `options` goes inside the rule's own object. A selector can be an instance name, which covers everything that instance
places, and can also use a finding's source pointer, flattened entity pointer,
or placement pointer. A shared template pointer can match several placements.
Unknown rule IDs raise `ValueError`. Compilation and its diagnostics precede
lint configuration.

### Before-and-after lint examples

Each row gives the exact diagnostic message for the before case. The after
case produces no finding for that code. Dimensions and centre coordinates
are in metres unless specified.

| Code | Before | Diagnostic message | After |
| --- | --- | --- | --- |
| KFL500 | Suppress KFL501 on `b`, which already has a mass | Suppression for KFL501 at 'b' matched no finding | Remove the stale suppression. |
| KFL501 | Omit mass on `b` | Body 'b' has no mass. SDF defaults to 1.0 kg and URDF omits mass | Set mass to 1 kg. |
| KFL502 | Give revolute joint `j` no position limits | Movable joint 'j' has no position limits | Set limits to −1 and 1 rad. |
| KFL503 | Give joint `j` axis `[0, 0, 2]` | Joint 'j' has a non-unit axis (norm 2) | Use `[0, 0, 1]` (norm 1). |
| KFL504 | Omit collision on `b` | Body 'b' has no collision geometry | Add a collision box. |
| KFL505 | Give `c`, the child of revolute joint `j`, mass 0 kg | Body 'c' has zero mass and is the child of movable joint 'j' | Set mass to 1 kg. |
| KFL506 | Name a frame `B` and a body `b` | Frame 'B' differs from body 'b' only in case | Rename the frame to `tool`. |
| KFL507 | Give `b` mass 5 kg and a unit collision box | Body 'b' has density 5 kg/m3 (mass 5 kg over the collision box volume 1 m3), outside the plausible range [50, 25000] kg/m3 | Verify the mass and set it to 500 kg (500 kg/m³). |
| KFL508 | Give `b` a unit collision box with scale `[0.001, 0.001, 0.001]` | Body 'b' collision box has scale (0.001, 0.001, 0.001), which SDF and URDF export ignore (the size is written unscaled); expected no scale or (1, 1, 1) | Remove scale and write the intended size `[0.001, 0.001, 0.001]` directly. |
| KFL509 | Give `b` a collision mesh with scale `[1, 0, 1]` | Body 'b' collision mesh has scale (1, 0, 1); zero collapses an axis, expected every component > 0 | Use the intended scale `[1, 1, 1]`. |
| KFL510 | Give `b` a unit visual box and a `[1, 1, 0.25]` collision box | Body 'b' visual box extent (1, 1, 1) m and collision box extent (1, 1, 0.25) m differ by a factor of 4, above the limit 1.5 | Increase the collision height to 0.8 m (factor 1.25). |
| KFL511 | Give `b` a collision box of size `[0.0005, 1, 1]` | Body 'b' collision box extent (0.0005, 1, 1) m in the link frame: x = 0.0005 m is below the limit 0.001 m (a unit slip such as millimetres written as metres?) | Correct the width to the intended 0.5 m. |
| KFL512 | Give `b` a collision mesh | Body 'b' collision mesh has no measurable bounds (Kinforge does not read mesh files), so the density, extent, dimension and centre-offset checks (KFL507, KFL510, KFL511, KFL515) cannot run on it; its size and placement are unverified | Use a primitive collision shape where suitable. |
| KFL513 | Enable KFL513 and give `b` mass 2 kg and a unit collision box with no inertial | Body 'b' has mass 2 kg but no inertial tensor or centre of mass: SDF writes the mass alone and URDF derives a uniform-density tensor from a primitive (KF414) | Author a centred inertial with mass 2 kg and diagonal entries 1/3 kg·m² for the uniform box. |
| KFL514 | Mate `b` to `a/out`, a port below revolute joint `a/swing` | Placement 'b' is mated to 'a/out', which moves with joint 'a/swing'; the placement is positioned once at the initial state and does not follow that joint | Mate `b` to a port on the base of `a`, above the joint. |
| KFL515 | Give `b` a 0.29 m long visual cylinder and a collision box, both with default origins | Body 'b' visual and collision centres are 145 mm apart in the body frame, above the limit 0.1 m | Place the collision box centre at Z = 0.145 m in the compiled geometry (0 mm apart). |

If a collision box deliberately covers only a guard's lower contact zone,
suppress KFL515 for that body using a reason such as
`The simplified collision box covers the lower contact zone.` Another body
with the same 145 mm offset still produces a finding.

## CLI exit statuses

| Status | Meaning |
| --- | --- |
| 0 | Success |
| 1 | Invalid model, export failure, lint error finding, or `migrate --check` found changes (diagnostics on stderr) |
| 2 | Usage error from argument parsing |
| 3 | Internal error: a single stderr line, or a traceback with `--debug` or `KINFORGE_DEBUG=1` |
| 4 | `kinforge diff` found changes that match `--fail-on` |
| 5 | `kinforge test`: an assertion failed |
| 6 | `kinforge test`: no test was collected, unless `--allow-empty` |
| 7 | `kinforge diff` of URDF or SDF files: no change matched, but an input was only partly read |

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
