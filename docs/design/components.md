# Local components with typed parameters (design for #47)

Status: implemented in #47. It builds on schema 1.1 (additive, optional fields only) and
feeds #48 (repeat), #49 (mating), #50 (assets) and #51 (locks).

## Problem

An assembly groups *global* body, joint and frame templates of one document, so
two conveyors of different lengths need duplicated bodies. A **component** is a
named, versioned template in its own local file with typed parameters. Placing it
binds the parameters and expands it into an ordinary assembly before the normal
compiler runs. Everything is data: no scripts, no expressions, no network.

## Component file

`parts/conveyor.component.json`, UTF-8 JSON, strict (unknown keys are errors):

```json
{
  "format": "kinforge.component/1",
  "name": "conveyor",
  "version": "1",
  "parameters": {
    "length":       { "type": "length",  "unit": "m",  "default": 2.0, "minimum": 0.5, "maximum": 10.0 },
    "rollers":      { "type": "integer", "minimum": 1, "maximum": 64 },
    "guard_rails":  { "type": "boolean", "default": true }
  },
  "model": {
    "bodies": [
      { "name": "frame", "mass": 40.0,
        "collision": { "type": "box", "size": [ {"param": "length"}, 0.4, 0.1 ] } }
    ],
    "joints": [],
    "frames": [
      { "name": "in_port",  "attached_to": "frame", "pose": { "xyz": [ {"param": "length", "scale": -0.5}, 0, 0.05 ] } },
      { "name": "out_port", "attached_to": "frame", "pose": { "xyz": [ {"param": "length", "scale":  0.5}, 0, 0.05 ] } }
    ]
  },
  "assembly": { "root": "frame" },
  "ports": { "in": "in_port", "out": "out_port" }
}
```

- `format` selects the component profile (own version, independent of the document
  version). `name` is a local name; `version` is a short string of digits and dots
  (`"1"`, `"2.1"`). Versions are compared for *equality*; there is no range
  resolution or ordering.
- `model` has the same members as a 1.1 `model` (bodies, joints, frames, including
  `inertial`). `assembly` is the one assembly the component provides: `root` is
  required, `bodies` and `joints` default to every member. Names are local to the
  component.
- `ports` maps a port name to an existing frame of the component; #49 mates
  placements through ports.
- Reserved but rejected in this version: `includes` (nested components; the cycle
  detection of #48 waits for it). Repetition is `repeats`, below.

### Parameters

| `type` | Accepted JSON | `unit` | Notes |
| --- | --- | --- | --- |
| `length` | number (not boolean) | `"m"` | finite |
| `angle` | number (not boolean) | `"rad"` | finite |
| `integer` | integer literal | none | `5` accepted; `5.0`, `"5"`, `true` rejected |
| `boolean` | `true` or `false` | none | `1` and `"true"` rejected |

Units are SI only in this version; `unit` is required for `length` and `angle` and
must match, so a file states its unit explicitly and a future `mm` or `deg` is an
additive extension. `default`, `minimum` and `maximum` use the same type, bounds
are inclusive, and a default must satisfy its own bounds. A parameter without a
default is required.

### Substitution

Anywhere the model takes a number, a component file may write
`{"param": "<name>", "scale": s, "offset": o}` (`scale` default 1, `offset` default
0, both finite numbers). The value is `bound * s + o`. For arithmetic between
parameters see [Expressions and constraints](#expressions-and-constraints); there are
no conditionals and no strings. The reference
replaces the number before the model is validated, so every validation error keeps
the pointer of the component file.

A reference must match the **kind of the position** it fills, which is what makes
the parameters typed:

| Kind | Positions | Parameter `type` |
| --- | --- | --- |
| length | `xyz` of poses and joint origins, geometry `size`, `radius`, `length`, prismatic joint limits | `length` |
| angle | `rpy`, revolute joint limits | `angle` |
| mass | a body's `mass` and `inertial.mass` | `mass` |
| inertia | `inertial` `ixx`, `iyy`, `izz`, `ixy`, `ixz`, `iyz` | none directly; build it, for example `mass * radius * radius` |
| count | `count` of a repeat group (a reference or an integer expression) | `integer` |
| none | joint `axis`, mesh `scale`, `scale` and `offset` of a reference | not allowed |

A mismatch (a `length` in `rpy`, an `angle` in `size`, any reference in a "none"
position) is KF216, and `scale` stays dimensionless. `boolean` parameters are
recorded and bound; #48 consumes them (`if` and repeat guards), not number
positions.

### Expressions and constraints

A number may also be an **expression**: a tree of numbers, parameter references and the
operators `add`, `sub`, `mul`, `div` (two arguments) and `neg` (one):

```json
{ "op": "div", "args": [
    { "op": "sub", "args": [{ "param": "length" }, { "op": "mul", "args": [2, { "param": "end_margin" }] }] },
    { "op": "sub", "args": [{ "param": "roller_count" }, 1] } ] }
```

That is the pitch of the roller conveyor, `(length - 2 * end_margin) / (roller_count - 1)`.
It is still data: a closed set of operators, no variables, loops, functions,
conditionals or strings, evaluated once when a placement binds. Plain numbers and the
affine references above work unchanged and may appear anywhere inside an expression.

- **Typing.** Operands are typed by dimensional analysis over length, mass and angle.
  Parameter types are `length` (m), `angle` (rad), `integer`, `mass` (kg), `density`
  (kg/m^3) and `boolean` (not numeric). `add` and `sub` need equal dimensions; `mul` and
  `div` add and subtract them, so `density * pi * r * r * length` is a mass and
  `mass / 12 * (w * w + h * h)` is a moment of inertia (kg*m^2). A plain number adopts the
  kind of its neighbour (like the `offset` of a reference). A position takes the
  dimensions it is documented to take (table above): a length expression where a length
  goes, a mass for `mass`, a moment of inertia for the tensor, an integer expression for a
  repeat `count`. Anything else, a malformed tree and a boolean parameter are `KF216`, at
  the position, naming the kinds ("takes a mass, the expression is a length").
- **Guards.** Division by zero, and any intermediate or final value that is not finite,
  is `KF217` at the expression with the bound values (`count=5`) and the binding
  pointers, never an internal error. An expression nests at most 8 levels and has at most
  64 parts (checked iteratively before it is evaluated); a repeat's own offset shifts add
  one level during expansion, which evaluation tolerates.
- **Where.** Every numeric position of the model, a repeat group's `count` and `spacing`,
  and the operands of a constraint.
- **Constraints.** A component may list `constraints`, each
  `{"require": {"op": "ge"|"gt"|"le"|"lt", "args": [a, b]}, "message": "..."}` over two
  expressions of one kind. They are checked for each placement after binding (and before
  anything is expanded); a violation is `KF218` at `file#/constraints/N/require` with the
  rendered inequality, both sides and the values, for example
  `constraint (length - 2 * end_margin) / (roller_count - 1) >= 2 * roller_radius fails
  for 'infeed' of parametric_conveyor@1: 0.0484848 >= 0.08 is false (length=5.0, ...):
  rollers closer than one diameter would intersect`. All violations of a placement are
  reported together, with the overriding parameter pointers as related locations.
- **Schemas.** Expressions and constraints live in component files, so
  `component-v1.json` is extended (`constraints`, and an expression is accepted wherever a
  number or reference is); documents (`v1.1.json`) are unchanged.

### Parametric mass and inertia

A component's `inertial` (and a body's `mass`) may use parameters and expressions, so the
mass properties follow the geometry. Two ways, which give the same numbers:

- **Derived (`from`), the usual way.** `{"mass": <expression>, "from": "collision"}` asks
  for the tensor of a uniform solid with the geometry's shape. The mass is an expression
  over the parameters (`roller_density * pi * r * r * L`); the tensor, and the centre of
  mass and its axes, come from the geometry, which already follows the parameters. This is
  what the conveyor example uses for its frame (a box) and its rollers (cylinders).
- **Written out.** When the geometry is not a primitive, or the body is not a uniform
  solid, write the tensor with expressions. For the roller (a cylinder of radius `r` and
  length `L`, axis +Z, the geometry rule):

| Field | Expression |
| --- | --- |
| `mass` | `roller_density * pi * r * r * L` |
| `pose.xyz` | `[0, 0, L / 2]` (the centre of mass, half a length along +Z) |
| `ixx`, `iyy` | `mass / 12 * (3 * r * r + L * L)` |
| `izz` | `mass * r * r / 2` |

`tests/test_inertial_params.py` builds the conveyor both ways and requires equal mass,
tensor and centre of mass to 1e-12 for three parameter sets. The densities are parameters
(`kg/m^3`, with bounds). A written tensor is checked after binding, so an impossible one
(the triangle inequality) or a non-positive mass is a located `KF103` at the field with the
parameter pointers as related locations; a derived tensor reports `KF312` where the geometry
cannot be derived from (a mesh, a scaled primitive).

## Referencing components from a 1.1 document

```json
{
  "version": "1.1",
  "components": [ { "name": "conveyor", "version": "1", "path": "parts/conveyor.component.json" } ],
  "model": { "bodies": [], "joints": [], "frames": [] },
  "instances": [
    { "name": "belt_a", "component": "conveyor@1", "parameters": { "length": 5.0, "rollers": 12 },
      "pose": { "xyz": [0, 0, 0] }, "initial_joints": {}, "static": true }
  ]
}
```

- `components[]` declares what the document depends on: a local `name`, the pinned
  `version` and a `path`. The pair (`name`, `version`) is unique. The loaded file
  must declare the same `name` and `version`, or the reference fails.
- A placement uses `component: "name@version"` **instead of** `assembly`
  (exactly one of them), plus optional `parameters`. `namespace`, `pose`,
  `initial_joints` and `static` mean the same as for assemblies. `initial_joints`
  keys are joint names local to the component; `parameters` is for parameters only,
  so placement state and design parameters stay separate.
- `path` is relative to the document's directory, uses `/`, and must stay inside
  that directory tree after resolving symlinks (the same confinement rule and
  helper as the asset resolver of #50: resolve against the owner, reject absolute
  paths, drive letters, URL schemes and escapes). The file is read once.
- `model` and `assemblies` of the document keep working; the two forms can mix in
  one document.

### Binding and precedence

For each declared parameter: explicit override from the placement, else the
declared default, else error (missing required). Overrides for undeclared names,
values of the wrong type and values outside the bounds are errors. Every binding
records its value, its source (`override` or `default`) and the pointer of the
override (`/instances/0/parameters/length`) or of the default
(`parts/conveyor.component.json#/parameters/length/default`). The compiled
instance carries `component` (`"conveyor@1"`) and `parameters` (name to value).

## Loading: components are resolved when the document is loaded

`load_document(path)` reads every declared component file once, validates its shape
(strict model, parameter declarations, ports, substitution references) and keeps the
parsed definitions on the document together with each file's relative POSIX path
and the SHA-256 of the bytes it read. `parse_object(data, *, base_dir=None)` takes
the directory explicitly; a document that declares components and gets no
`base_dir` fails with KF210 ("cannot read component files without a base
directory"), a document without components never needs one. Because the definitions
travel with the document, **compile needs no path**: `api.compile`, the CLI,
`migrate`, `diff`, `lint`, `inspect`, the assertions and the viewer are unchanged.
`kinforge migrate` copies a 1.1 document with components as it copies any other.
This is the same owner-path mechanism #50 plans (a loaded document knows its source),
and #51 walks one list.

## Lowering and name scoping

`bind_parameters(doc)` yields one `BoundComponent` per component placement;
lowering turns it into the same objects the assembly path uses: body, joint and
frame templates built from the substituted model, plus one `Assembly`. These
templates are **per placement**, so two `conveyor` placements with different
lengths never clash even though both define `frame`. `_expand` is refactored once to look up templates **per placement**: an assembly
placement gets the document's global tables, a component placement gets its bound
tables, and both go through `_instantiate_assembly`. There is no parallel
`compile_v11`; the refactor is behaviour-preserving for 0.1 and 1.0. The compiled keys
follow the existing rule `namespace/local` (`belt_a/frame`, `belt_a/in_port`), duplicate keys
are caught by `_reserve_names` (KF301 and KF303), and the document-level `model`
templates are untouched. Component-local names are checked with the same
identity rules (KF204, KF205, reserved `__fixed`) per file. Two validators that assume
assemblies get a component branch: the 1.x reference check validates a placement's
`initial_joints` against the *bound component's* joints (not the document's
`model.joints`), and the v0 instance check accepts `component` placements. Component
members are validated as their own small model, so diagnostics point at the
author's files, not at a v0-shaped copy.

## Diagnostics

Pointers are RFC 6901 pointers into the file that contains the error. For any file
other than the root document the pointer is prefixed with the document-relative
path and `#`: `parts/conveyor.component.json#/model/bodies/0/mass`. Root pointers
stay unchanged, so existing outputs do not move. This extends the documented
meaning of `Diagnostic.pointer` (a pointer into the source) instead of adding a field
that would change every diagnostic's JSON; `docs/diagnostics.md` records the
convention and consumers that split pointers (the lint selectors, `_owned`, the
review package) are checked in the implementation. `related` points from an override
to its declaration and from a substituted field to the binding that produced it.

New codes (KF2xx input and reference; the next free numbers):

| Code | Meaning |
| --- | --- |
| KF209 | `component` reference is malformed or names no declared (`name@version`) component; or a placement has both or neither of `assembly` and `component`; or `parameters` is used with `assembly` |
| KF210 | A component file is missing or unreadable, or components are declared without a base directory. A component file that is not JSON or violates its schema keeps KF101 and KF103, with the file prefix on the pointer |
| KF211 | Declared `name` or `version` differs from the file, or the path is absolute, escapes the document tree or uses a scheme |
| KF212 | Override names an undeclared parameter |
| KF213 | Override has the wrong type (fractional integer, boolean for a number, number for a boolean) |
| KF214 | Override or default is outside the declared bounds, or a default violates its own bounds |
| KF215 | A required parameter has no override and no default |
| KF216 | Invalid parameter declaration (unknown type, missing or wrong `unit`, bounds out of order) or invalid `{"param": ...}` reference (undeclared, boolean, wrong kind for its position, bad `scale` or `offset`) |

Expansion failures after binding reuse the existing KF2xx and KF3xx codes at the
component file's pointer.

## Compatibility and surfaces

- `0.1` and `1.0` documents are unchanged: `components`, `component` and
  `parameters` are rejected with KF103 there, goldens do not move.
- 1.1 gains the optional `components` array and the `component` and `parameters`
  placement fields; `kinforge/schema/v1.1.json` is extended in place (1.1 is still
  unreleased) with its digest updated in the compatibility test, and the component
  file has its own editor schema, `kinforge/schema/component-v1.json`. Both are
  packaged and covered by the same accepts-and-rejects corpus as the runtime.
- **`diff` and `impact` are in scope.** Without them a parameter edit (`length` 2 to 5)
  would move `belt_a/out_port` with no direct change and no cause, breaking the rule
  that every impact cites one. `_compare_instance` compares `component` and
  `parameters/<name>` (units from the declaration), a `component` change record is
  added per declared (`name`, `version`) whose file SHA-256 differs, and `impact`
  seeds the instance root of every placement of that component. Comparing *what* in
  a component file changed is a follow-up; the digest record is the cause for now.
- `lint` and the viewer use the compiled objects and need no change.

## Repeats

Two forms, both bounded and deterministic. Generated names use a fixed four-digit
index (`roller_0003`), so appending an item never renames the others.

**Members of a component** (`repeats` in the component file, beside `model`):

```json
"repeats": [{
  "index": "i",
  "count": { "param": "rollers" },
  "spacing": [{ "param": "pitch" }, 0, 0],
  "bodies": [{ "name": "roller_{i}", "mass": 0.5 }],
  "joints": [{ "name": "roller_{i}_joint", "type": "revolute",
               "parent": "frame", "child": "roller_{i}", "origin": { "xyz": [0, 0, 0.1] } }]
}]
```

- Order: bind the parameters, resolve `count` and `spacing`, check the limits,
  expand, substitute the remaining references, then validate and lower as for any
  component. Generated members are ordinary templates, so a clash with a
  hand-written name is KF205 and every graph check applies.
- `count` is an integer or a bare reference to an `integer` parameter; `spacing` is
  three lengths (numbers or references, in the parent frame). Spacing cannot be
  computed from other parameters without an expression (see
  [Expressions and constraints](#expressions-and-constraints)), so a conveyor could take `pitch` as its
  own parameter.
- `{index}` must appear exactly once in a member's `name` and is replaced in `name`,
  `parent`, `child` and `attached_to`. Generated bodies and joints join the
  component's assembly automatically. A port may name a generated frame
  (`tag_0002`); it is checked after expansion (KF201).
- Offset: copy `k` adds `k * spacing` to the `origin.xyz` of each joint and the
  `pose.xyz` of each frame whose `parent` or `attached_to` does not contain the
  placeholder (attached outside the group). A member attached to another member of
  the group is relative to it and is not shifted. Rotations never change.
- Groups do not nest, so there is no depth to bound. A validation error on a
  generated member points at its template, for example
  `parts/rack.component.json#/repeats/0/bodies/0/mass`.

**Placements** (`repeat` on an instance of a 1.1 document):
`{"count": 3, "spacing": [0, 0.8, 0]}` expands to `<name>_0000`, `<name>_0001`, ...
with `pose.xyz + k * spacing`; a `namespace` becomes `<namespace>_0000`. Each copy
goes through the ordinary placement checks (KF301, KF303). A component is lowered
once per authored placement, not once per copy. The compiled instances carry
`source` (the authored `/instances/N`) and `repeat_index`; they are `None` for
placements that are not generated. `kinforge diff` compares `repeat/count` and
`repeat/spacing/x|y|z` of the authored placement.

Spacing on a placement is applied in the world axes, whatever the placement's `rpy`; spacing inside a component is in the parent frame, so a rotated line of copies is a rotated component, not a rotated spacing. An offset that overflows to a non-finite number is `KF308` at `repeat/spacing`.

**Limits** (KF308, at the `count` pointer, before anything is generated): a count is
an integer from 1 to 1024, the whole document generates at most 100000 bodies and one component at most 100000 generated members (bodies, joints and frames).

## How it composes

- **#48 repeat (implemented, see [Repeats](#repeats)).** Cycle detection waits for
  `includes`, which does not exist yet.
- **#49 mating.** `attach.port` names a key of `ports`; the port's frame pose comes
  from the lowered component, so a mated placement needs no extra file access.
- **#50 assets.** A mesh `uri` inside a component is resolved against the directory
  of *that component file* (the owner), recorded with its original URI and the
  component pointer. Lowering keeps the owner path per body so `resolve_uri(owner=...)`
  works unchanged.
- **#51 locks.** Loading yields, per component, the document-relative POSIX path,
  `name`, `version` and the SHA-256 of the bytes that were read (read once). A lock
  is exactly that list plus the assets from #50, walked in sorted order.
- **Distribution** (docs/component-distribution.md): this is the offline local-file
  tier; a registry or archive would only change how files reach the directory.

## Rejected alternatives

- **Instance-level overrides of arbitrary fields.** Unbounded, untyped, and breaks
  the "one declared interface" idea.
- **Expression strings** (`"length / 2"`). A parser, errors and security surface for
  a need that `scale` and `offset` already cover.
- **Inline `components` objects in the document.** Prevents reuse across documents
  and makes #51 locking trivial only for the root; local files give a reusable unit.
- **Version ranges.** Needs a resolver and makes builds depend on what is on disk;
  exact pins plus a lock are enough for local files.
- **Name mangling of component templates into the global template table.** Produces
  keys like `belt_a/conveyor_ab12/frame` and a hash in every name; per-placement
  template tables keep keys stable.

## Tests, examples and consumers

`examples/conveyor_component.json` with `examples/parts/conveyor.component.json`
(the file is in a subdirectory so the `examples/*.json` globs only see documents).
Those globs are consumers to check: the CI "compile every example" loop (the example
must build to SDF), `tests/test_migrate.py` (1.1 documents migrate with target 1.1),
`tests/test_inertial_export.py`, `tests/test_schema_1_1.py` and the lint sweep.
Acceptance rows: length override 5.0 m gives an effective binding of 5.0 m with
source `override`; a fractional roller count is rejected at the override with the
expected integer type; no override uses the default or reports the missing required
parameter. Also: bool for integer and for length, unknown parameter, version and path
errors, a goldens-unchanged check and strict `StrictInt`/number checks (pydantic
`StrictFloat` accepts the integer `5` and rejects `true`; `StrictInt` rejects `5.0`).

## Decisions for the lead

1. Components live in **local files** (as instructed) instead of the inline
   `components` objects the issue sketches; the related pointer becomes
   `parts/conveyor.component.json#/parameters/length`.
2. **`scale` and `offset`** on a reference, or plain substitution only? The affine form
   is what ports at +-length/2 need; plain substitution is the minimal alternative.
3. **`v1.1.json` is extended in place** (1.1 is unreleased; its digest changes);
   #48 and #49 edit the same file, so they land one at a time.
4. **One assembly per component** and **exact version equality**.
5. **Reserve KF209 to KF218** (KF217 and KF218, expressions and constraints, were added by #52; taken from `docs/diagnostics.md` on master; the open
   asset PR #142 uses KF106 to KF109, lint #143 also uses KF106 and should be
   reconciled separately).
