# YAML authoring decision (#68)

**Defer YAML as an input format.** Keep JSON the only normative syntax. Nothing in the
repository shows that JSON syntax is what slows authors down, and a second syntax would
add a dependency, a second source of scalar-typing surprises and a location problem the
JSON loader does not solve yet. If the evidence below changes, the safe subset and the
smallest design are recorded here so the prototype can start from a decision, not from
scratch.

## Is it worth it?

| Question | Evidence | Verdict |
| --- | --- | --- |
| Is authoring friction shown? | The [#66 assessment](assessment.md) lists the onboarding and authoring-speed claims as **Unknown**: the workcell benchmark ([#30](../benchmarks/workcell/PROTOCOL.md)) has no real participants and the external study (#65) has not run. No debrief names JSON syntax (quotes, commas, no comments) as a cause. | Not shown |
| What would YAML buy? | Comments, no quoting of keys, no trailing-comma errors. Hand-flowed YAML is about the size of the examples: the packaged arm examples are 20 to 30 % fewer bytes as YAML (1388 to 1095 for `simple_arm`, 5420 to 3739 for `industrial_arm`, from `safe_dump`) and, written in block style, 1.1 to 1.8 times as many lines. The gain is mostly comments. | Modest |
| What does it cost? | A dependency (below), a second reader to keep strict, YAML's scalar rules (below), and source locations (below). | Real |
| Is there a cheaper fix for what it buys? | Comments are the one thing JSON cannot do. Files that need prose already have `docs/`, example READMEs and the review report; a `kinforge example` copy is a starting point. | Not tried |

## Facts checked against the current loader

Run with `kinforge.load` on edited copies of `examples/simple_arm.json`:

| Input change | Today |
| --- | --- |
| `"mass": 5.0, "mass": 7.0` in one object | Rejected, `KF103` "Duplicate object key 'mass'" at the **enclosing object** (`/model/bodies/0`), not at the second key, and the first is not named |
| `"mass": "5"` | Accepted as 5.0 |
| `"mass": true` | Accepted as 1.0 |
| `"mass": null` | Accepted (no mass) |
| `"version": 0.1` (a number) | `KF102` at `/version` |

The legacy `0.1` and `1.0` profiles read numeric fields in Pydantic's lax mode (see
[schema](schema.md#numeric-rules-for-the-legacy-profile)); making them strict would be a
behaviour change that needs a schema version, so it is not a YAML prerequisite. It is why
a YAML reader must never hand the validator a value that YAML invented.

PyYAML 6.0.4 (checked in the shared environment) reads, with its default safe loader:

| YAML text | PyYAML value | Hazard |
| --- | --- | --- |
| `version: 1.0` | float `1.0` | Fails with `KF102`; the string needs quotes |
| `a: yes`, `b: no`, `c: on` | `True`, `False`, `True` | YAML 1.1 booleans; the lax model then reads `True` as 1.0 |
| `e: 017` | int `15` | YAML 1.1 octal |
| `f: 1:30` | int `90` | YAML 1.1 sexagesimal |
| `h: 1e3` | the string `'1e3'` | YAML 1.1 wants a dot, so a valid JSON number is a string |
| `k: 2001-01-01` | a `date` object | Not JSON-compatible |
| `<<: *x`, `&a`, `*a` | anchors and merge keys expand | Allowed by the safe loader; an alias bomb loads in 1 ms because objects are shared, and walking them is where the cost appears |
| `m: 5.0` twice | `{'m': 7.0}` | Last key wins, silently |
| `!!python/object/apply:...` | `ConstructorError` | Safe loader refuses tags |

## The safe subset, if it ever proceeds

A `.yaml` or `.yml` file is read as **YAML 1.2 core schema data**, one document, and
becomes the same plain `dict` that `read_object` returns for JSON, before version
dispatch. Anything outside the subset is `KF101` naming the file, the line and the
reason:

- Mappings, sequences and scalars only; block or flow style; comments allowed.
- **No anchors, aliases or merge keys**, no tags (explicit or custom), no directives, no
  second document, no complex (`? `) keys, no non-string keys.
- **No duplicate keys**: an error at the second key that names the first.
- Scalars follow the 1.2 core schema only: `true` and `false`, `null` and `~`, decimal
  integers, decimal floats with an optional exponent, and strings otherwise. `yes`, `no`,
  `on`, `off`, octals, sexagesimals, underscores, dates and timestamps are strings, so the
  validator reports them at their pointer rather than reading them as numbers.
- The same `Limits` as JSON (file size, depth, array items, integer digits).
- Constructors never run: the loader walks the parsed node tree itself and builds plain
  `dict`, `list`, `str`, `int`, `float`, `bool` and `None`, which also gives it each
  key's line and column.

## Dependency options

**Decision: no dependency is added now.** If a prototype is ever wanted, the choice is
**ruamel.yaml as an optional extra** (`kinforge[yaml]`), not PyYAML: it follows YAML 1.2
and rejects duplicate keys by default, which are the two behaviours this subset needs
from the parser. That is a choice recorded in advance, not a measurement: nothing of
ruamel.yaml was run here, so its scalar and duplicate-key behaviour must be re-checked
against the subset below before any code is written (the PyYAML rows above were run).

| Option | For | Against |
| --- | --- | --- |
| PyYAML as an optional extra | MIT, ubiquitous, pure-Python with an optional C extension (about 0.9 MB installed here with the extension), `compose` gives node marks for line and column, already present in most CI images | YAML 1.1 resolver, so the loader must ignore its implicit resolvers and walk nodes (as above); needs the strictness code above |
| **ruamel.yaml as an extra (the choice)** | YAML 1.2, duplicate keys rejected by default, round-trip | Larger API and install (adds `ruamel.yaml.clib`), a second parser to learn, heavier for a data-only use |
| A small subset parser of our own | No dependency | A parser is where the bugs and CVEs live; YAML's indentation and flow rules are not small |
| Defer, keep JSON | No new code or dependency | No comments |

The core install stays `pydantic` and `defusedxml`. Whichever parser is chosen is an
**extra**: JSON use never imports it, and a `.yaml` path without it is `KF101` with the
install command, as the issue requires.

## What would have to be true first

1. The duplicate-key diagnostic points at the second key and names the first (today
   `KF103` at the enclosing object). This helps JSON too, so it can land alone.
2. `Diagnostic` gets an optional source location (`line`, `column`), added to `to_json` as
   an optional field. JSON could fill it later; today a truncated file puts the line in
   the message text and the pointer is empty.
3. Evidence of friction: real debrief answers from [#30](../benchmarks/workcell/PROTOCOL.md)
   or the external study that name syntax (comments, quoting, commas) among the costs.

## If the experiment proceeds

`kinforge/parser/yaml_loader.py` behind the `yaml` extra (ruamel.yaml); selection by suffix in `read_object`;
fixtures `tests/fixtures/simple_arm.yaml` and `industrial_arm.yaml`;
`tests/test_yaml_loader.py` asserting an equal `CompiledModel` and byte-identical SDF,
URDF and sidecars against the JSON examples, the duplicate `mass` key at the second
occurrence with the first location, an unquoted `version: 1.0`, each excluded construct
(anchor, merge key, tag, second document, non-string key, `yes`), the limits, and the
missing-extra message. JSON stays normative; the YAML loader adds no schema rules.

## When to revisit

Reopen this when real study results name JSON syntax as a cost, or when users ask for
comments in model files. Until then #68 is answered by this record.
