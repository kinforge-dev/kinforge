# Review package layout

`kinforge/review/` is a library package for offline review of authored and
native models. Its modules, added by separate changes, are:

| Module | Issue | Role |
| --- | --- | --- |
| `query.py` | #24 | Resolve a local or qualified name, and inspect ownership, joint states and frame transforms |
| `diff.py` | #25 | Typed semantic diff of two authored files |
| `impact.py` | #26 | Map each change to the frames it moves, and explain the cause |
| `report.py` | #27 | Render `DiffResult` and impact results as text, Markdown and JSON |
| `native.py` | #57 | Compare two pre-expanded URDF files by link and joint name |
| `native_sdf.py` | #57 | Compare two SDF world or model files as placed models |
| `visual.py` | #69 | Orthographic SVG visual-diff prototype for two compiled models |

`__init__.py` is empty. Callers import from the module they need, so the
package has no import side effects and no module has to load the others.

## Dependency direction

```text
cli  ->  review  ->  compiler  ->  model
                 ->  parser    ->  model
                 ->  errors, utils
```

`review` may import `compiler`, `importers`, `model`, `parser`, `errors` and `utils`.
Nothing under `review` imports `cli`; `cli`, `assertions` and `migrate` call
`review` helpers without reverse dependencies. Within the package, `impact.py` may import `diff.py` and `query.py`,
and `report.py` may import `diff.py` and `impact.py`. `diff.py` and
`query.py` import no other review module. The CLI owns argument parsing, exit statuses and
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
- `DiffResult` also holds the compiled `base` and `head` models as
  read-only references. They are excluded from equality, `repr` and
  `to_json()`. `impact.py` uses them for kinematics and finds template
  members through `members_for()`, so it does not recompile.
- A body's `inertial` is compared field by field: `inertial/mass`,
  `inertial/pose/xyz/N` and `inertial/pose/rpy` (the centre of mass, with the
  length and angle tolerances), the tensor components `inertial/ixx` to
  `inertial/iyz` (unit `kg*m^2`), and `inertial/source`, which reads
  `tensor` (written out), `from collision` or `from visual` (derived), or, for a
  URDF or a model built in Python, `authored`, `computed:collision` or
  `computed:visual`. Mass and tensor use the relative tolerance
  (`--relative-tol`, default 1e-9 of the larger value; a tensor component is
  judged against the largest diagonal moment of either side). A derived
  tensor has no numbers to compare: an edit to its density shows as
  `inertial/mass`, a change of primitive as a geometry change, and a change
  of `from` as `inertial/source`. When the body's own `mass` and the inertial
  mass changed together, only `mass` is reported. An inertial that is added
  or removed is one `inertial` record. The JSON `tolerance` lists `relative`
  only when such a record is present.
- Limits and initial joint values take their unit and tolerance from the
  head joint's type. If the type changed, the type change is its own record
  and the numeric records use the head's unit.
- A pointer names the deepest authored location. When a field is omitted on
  one side, that side points at the nearest authored parent, for example
  `/model/bodies/0` for a removed `mass`. Values that a parser default
  filled in, such as an empty `initial_joints`, count as not authored. Added and removed entities fill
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

## Impact (`impact.py`)

`analyze(diff)` takes a `DiffResult` and uses the compiled `base` and `head`
models it carries. It adds no CLI and no rendering.

Forward kinematics is the oracle. Every body and frame is resolved on both
revisions, and an entity is reported when its world pose differs by more
than the diff tolerance (translation against `length`, orientation angle
against `angle`) or when it exists on one side only (`added` or `removed`,
never a zero pose). The seed rules below decide only which direct changes an
entity cites.

- **Geometry** resolves both revisions at the same joint positions: the
  base defaults are applied to the head for every joint that exists in both
  with the same type and a value inside the head's limits. Any other joint
  keeps its head default and is listed in `notes`.
- **State** compares the head at its own defaults with the head at those
  carried positions. It is attributed to the instance `initial_joints`
  changes of the joints that differ.
- **Seeds**, expanded to descendants and attached frames through
  `dependency_index()` on both revisions:
  - instance pose, namespace or assembly, or instance add or remove: the
    instance root;
  - template joint origin, axis, type, parent, child, or add or remove: the
    qualified child body in every instance;
  - template frame pose, `attached_to`, or add or remove: the qualified frame
    in every instance;
  - template body add or remove: the qualified body;
  - assembly change: the roots of its instances;
  - limits, mass, inertial and geometry seed nothing; they are causes that
    move no body or frame.
- A cause id is `kind/identity/field`, or `kind/identity#add` and
  `#remove`. The pointer is carried separately. A cause is a `placement`
  for kind `instance` and a `definition` otherwise. `ImpactResult.causes`
  lists every direct change, including those that move nothing.
- An entity reached by several causes is one `Impact` with sorted cause ids.
  Every impact cites at least one cause. Below a joint whose base position
  cannot be carried to the head, the `geometry` delta also contains the
  state change, `notes` names the joint, and the cited causes are every
  change to that joint's definition or initial value.
- `Impact.local_before` and `local_after` are the authored local poses: the
  instance pose for a root, the joint origin for another body, the frame
  pose for a frame.
- `to_json()` follows the conventions above, with `format`
  `kinforge.impact/1`.

## Report (`report.py`)

`render_text`, `render_markdown` and `render_json` take a `DiffResult` and an
`ImpactResult` and contain no comparison logic. Direct edits come first,
then derived motion grouped by instance. Text and Markdown stop at `limit`
rows and say how many were omitted; JSON always holds every record, in
metres and radians whatever `units` says, under `kinforge.report/1` with the
two result objects embedded. Markdown cells escape `\ | ` * _ [ ] < >`.

`kinforge diff` exits 4 when `--fail-on` (`direct`, `derived` or `any`) finds
a match. An invalid `BASE` or `HEAD` exits 1 through `ComparisonInputError`
and prints no report.

## Pull request model review (`scripts/model_review.py`)

`python scripts/model_review.py BASE HEAD OUTDIR [--tests-junit FILE] [--limit N]`
turns the model changes of a pull request into `summary.md` (Markdown),
`review.json` (every record) and `junit.xml` (one test case per model file).
It is a script, not a package module: it composes `compare`, `analyze` and the
`report` renderers and holds no comparison logic of its own.

- **Which files.** `git diff --name-status -M` between the merge base and the head;
  a model file is a `.json` blob with a supported `version` and a `model` object, at
  either revision. Added, removed, renamed and modified files are handled; a
  renamed file is compared with its old path. A change that touches no model file
  reports "No model files changed" and succeeds.
- **Data only.** Model files are read with `git show` and `git archive` (members are
  checked; links and special files are never extracted) into a temporary directory,
  and compared with the Kinforge in the running interpreter. In CI that is the base
  branch's tool, so nothing from the head is imported or executed. A model in a
  subdirectory brings its directory tree, so component files next to it load; a model
  in the repository root is read alone.
- **Failure.** Exit 1 when a model is invalid on either side (diagnostics labelled
  `base` or `head`), when the history is shallow or a revision is missing (the
  summary says "Comparison unavailable", never a clean report), or when a failing
  test in `--tests-junit` names a changed model path. Changes to a valid model
  never fail the job; there is no exit 4 here.
- **Features the pull request adds.** The base branch's tool cannot read a file that
  uses a field, value or version this pull request introduces. When the pull request
  changes `kinforge/schema/` or `kinforge/parser/` and the head file fails *only*
  with unknown-field, unknown-value (a literal such as `'box' or 'mesh'`) or
  unknown-version diagnostics, the file is reported as "Not reviewed: uses features
  this pull request adds; the base branch's Kinforge cannot read it" (a skipped
  JUnit case, `"reviewed": false` in `review.json`) and does not fail the job. Any
  other diagnostic in the same pass, a failing test naming the file, or the same
  error without a schema change is still a failure. Such a file is only really
  reviewed on the next pull request, once the base has the new schema.
- **Safety.** Every path and model name that reaches Markdown goes through
  `report.escape_markdown`. The summary is capped below the 1 MiB step-summary limit
  (rows per file default to 20; `review.json` holds everything).
