# Local components with typed parameters (design for #47)

Status: proposal. It builds on schema 1.1 (additive, optional fields only) and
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
- Reserved but rejected in this version: `includes` (nested components, #48 cycle
  detection) and `repeat` (#48).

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
0, both finite numbers). The value is `bound * s + o`. That is the whole language:
no arithmetic between parameters, no conditionals, no strings. A reference must
name a declared `length`, `angle` or `integer` parameter and replaces the number
before the model is validated, so every validation error keeps the pointer of the
component file. `boolean` parameters are recorded and bound; they are consumed by
#48 (`if`/repeat guards), not by number positions.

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
  that directory tree after resolving symlinks. Absolute paths, drive letters,
  URL schemes and `..` that escapes are errors. The file is read once per run.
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

## Lowering and name scoping

`bind_parameters(doc)` yields one `BoundComponent` per component placement;
lowering turns it into the same objects the assembly path uses: body, joint and
frame templates built from the substituted model, plus one `Assembly`. These
templates are **per placement**, so two `conveyor` placements with different
lengths never clash even though both define `frame`. Instantiation reuses
`_instantiate_assembly` with those templates, so the compiled keys follow the
existing rule `namespace/local` (`belt_a/frame`, `belt_a/in_port`), duplicate keys
are caught by `_reserve_names` (KF301 and KF303), and the document-level `model`
templates are untouched. Component-local names are checked with the same
identity rules (KF204, KF205, reserved `__fixed`) per file. The v0 re-validation of
`compile_v1` is bypassed for components (a `compile_v11` path), so diagnostics point
at the author's files, not at a v0-shaped copy.

## Diagnostics

Pointers are RFC 6901 pointers into the file that contains the error. For any file
other than the root document the pointer is prefixed with the document-relative
path and `#`: `parts/conveyor.component.json#/model/bodies/0/mass`. Root pointers
stay unchanged, so existing outputs do not move. `related` points from an override
to its declaration and from a substituted field to the binding that produced it.

New codes (KF2xx input and reference; the next free numbers):

| Code | Meaning |
| --- | --- |
| KF209 | `component` reference is malformed or names no declared (`name@version`) component; or a placement has both or neither of `assembly` and `component`; or `parameters` is used with `assembly` |
| KF210 | A component file cannot be used: missing, unreadable, not JSON or wrong `format` (wraps KF101 and KF103 with the file prefix) |
| KF211 | Declared `name` or `version` differs from the file, or the path is absolute, escapes the document tree or uses a scheme |
| KF212 | Override names an undeclared parameter |
| KF213 | Override has the wrong type (fractional integer, boolean for a number, number for a boolean) |
| KF214 | Override or default is outside the declared bounds, or a default violates its own bounds |
| KF215 | A required parameter has no override and no default |
| KF216 | Invalid parameter declaration (unknown type, missing or wrong `unit`, bounds out of order) or invalid `{"param": ...}` reference (undeclared, boolean, bad `scale` or `offset`) |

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
- `parse_object` stays a pure parse. `load_document(path)` remembers the document
  path; compiling a document with components needs it (or an explicit `base_dir`).
  Without one the compile fails with KF209 instead of guessing a directory.
- `kinforge diff`, `impact`, `lint` and the viewer treat a component placement via
  its compiled objects; comparing `component` and `parameters` themselves is a
  follow-up (the same gap as `inertial` and `static` today).

## How it composes

- **#48 repeat.** Pipeline: load, validate shape, bind, substitute, *expand repeat*,
  validate the lowered model, instantiate. `repeat.count` may be an
  `{"param": ...}` reference to an `integer` parameter, which is why integers exist.
  Generated names are `roller_003`-style, qualified by the same namespace rule.
  Placement-level repeat feeds `_build_instances`. Cycle detection runs over the
  `includes` graph.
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
