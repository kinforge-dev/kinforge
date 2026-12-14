# Python API

Use Kinforge from Python to validate JSON models, compile them, and export SDF
or URDF. Nothing here parses command-line arguments, installs a logging
handler or prints; `import kinforge` is quiet and loads the compiler and the
exporters only when you first use them.

```python
import kinforge

document = kinforge.load("examples/simple_arm.json")
model = kinforge.compile(document)
xml = kinforge.render(model, target="urdf", robot_name="arm")

# build() returns what it made and writes only when you give it a path
result = kinforge.build("examples/dual_arm.json", target="sdf")
print(len(result.xml), sorted(result.joint_states), [d.code for d in result.diagnostics])

kinforge.build("examples/dual_arm.json", "out/cell.sdf")  # also writes the files
```

## Loading

`load(source, *, base_dir=None, limits=...)` validates a `0.1`, `1.0` or `1.1` document from a
file or a mapping, and `loads(text, *, base_dir=None, limits=...)` validates JSON text, the
same split as `json.load` and `json.loads`:

| Call | `source` | Meaning |
| --- | --- | --- |
| `load` | a `str` or any path-like object | a file path, **always**: a `str` is never read as JSON, whatever it contains, so a file named `{arm}.json` loads |
| `load` | a `Mapping` | an already decoded document; it is not changed |
| `loads` | a `str` | JSON text |
| `loads` | `bytes` | UTF-8 JSON text |

Text and bytes get the same size, nesting, duplicate-key and schema checks as a
file and raise the same diagnostics. A mapping is validated the same way, except
that decoded data cannot repeat a key. `base_dir` is the folder that the
`components` paths of a `1.1` document are relative to: a file uses its own
folder (passing `base_dir` with a path is a `TypeError`), and text or a mapping
that declares components must pass it. `limits` is a `kinforge.limits.Limits` (see
[limits](limits.md)); text and files get every bound, and a mapping only the array
bound, since depth, integer digits and size are properties of text. The
diagnostics for text name `<text>` (or `<bytes>`) where a file's name would be. A document with no `version`, or an
unknown one, raises `KF102`.

```python
document = kinforge.load("models/arm.json")                                    # a file
document = kinforge.load(json.loads(path.read_text()))                         # a mapping
document = kinforge.loads('{"version": "0.1", "model": {"bodies": []}}')       # text
document = kinforge.loads(text, base_dir="models/")                            # with components
```

## Compiling and rendering

- `compile(document)` returns the compiled model for any schema version.
- `render(model, target="sdf")` returns UTF-8 XML bytes. SDF accepts
  `world_name` for multi-instance models. URDF accepts `robot_name`, which
  defaults to `"robot"`, and `instance`, which selects the one robot a URDF
  holds. A model with several instances raises `ExportError` (`KF402`)
  without `instance`.

## Building

`build(source, out=None, *, target=None, instance=None, robot_name=None,
world_name=None, base_dir=None, strict=False, allow=(), limits=...)` returns a
`BuildResult`.

- `source` is a file path, a decoded mapping, a loaded document or a compiled model (for JSON text, pass `loads(text)`). The source is loaded before the format is checked, so a bad source is reported first.
- The format is `target` (`"sdf"` or `"urdf"`) or the `.sdf` or `.urdf` suffix of
  `out`; with neither it raises `ExportError`.
- With `out`, the XML and the sibling `<stem>.<instance>.joint_states.json`
  sidecars are written together and atomically, exactly as `kinforge build`
  does (the CLI calls this function). Without `out`, nothing touches the disk.
- `strict=True` raises `ExportError` before writing when a capability finding is
  not covered by `allow`, as `kinforge build --strict --allow` does.
- URDF uses `robot_name`, else the stem of `out`, else `"robot"`.

`BuildResult` is a frozen dataclass:

| Field | Meaning |
| --- | --- |
| `target` | `"sdf"` or `"urdf"` |
| `xml` | the document, as UTF-8 bytes |
| `joint_states` | instance name to the bytes of its `joint_states.json` sidecar |
| `diagnostics` | the capability findings for this target, in a stable order (what the format cannot carry over exactly; the same as `kinforge check`) |
| `instance` | the instance a URDF robot was built from, else `None` |
| `model` | the compiled model; left out of `==` and `repr`, so two results compare by what they contain |

`result.files("out/cell.sdf")` returns the `{path: bytes}` mapping that `build`
writes for that path, so you can write, upload or hash the files yourself.

## Errors

Catch `SchemaValidationError`, `CompileError`, or `ExportError` for failures
during validation, compilation, or export. Catch their base class,
`KinforgeError`, to handle errors across phases. When available, the
`diagnostics` tuple contains `Diagnostic` records with machine-readable codes
and JSON pointers. See [Diagnostics](diagnostics.md). The CLI and the library
report the same codes for the same input, which a test checks.

The [notebooks](../notebooks/README.md) use this API step by step, and open in
Colab.

## Stability

The supported package-level API is `load`, `loads`, `compile`, `render`, `build`,
`BuildResult`, `KinforgeError`, `SchemaValidationError`, `CompileError`,
`ExportError`, `Diagnostic`, and `__version__`. These names are listed in
`kinforge.__all__` and a test compares them with a checked-in list.
`__version__` reads the installed package metadata and falls back to
`0+unknown` when metadata is unavailable.

What that promises:

- A name in `kinforge.__all__` keeps working with the arguments documented
  here. New parameters are added as keyword-only parameters with a default, and
  new fields are added to `BuildResult` at the end, so existing calls and
  keyword access keep working.
- Removing or changing a documented behaviour is announced first: the old form
  keeps working and raises a `DeprecationWarning` for at least one release, and
  the change is listed under *Changed* or *Removed* in the
  [changelog](../CHANGELOG.md).
- Diagnostic codes are stable identifiers; new codes may appear, and a code is
  not reused for a different meaning.
- Calls are independent: nothing is cached or shared between two calls in one
  process, and the same input gives the same bytes.
- `build` returned `None` before it returned a `BuildResult`; the files it writes
  are unchanged.

What it does not promise: anything under `kinforge.cli`, the private (underscore)
names, the exact wording of diagnostic messages, and the fields of the objects
`load` and `compile` return beyond what the schema documents.

### Older import paths

These keep working for existing code. They are not part of the promise above,
and new code should use the names above.

| Path | Notes |
| --- | --- |
| `kinforge.parser.loader.load_document`, `parse_object` | `load` is the same loader for files |
| `kinforge.compiler.compile_v0`, `compile_v1` (also in `compiler.compiler_v0` and `compiler_v1`), `CompiledModel`, `CompiledInstance` | `compile` picks the right one |
| `kinforge.exporters.sdf.render_sdf`, `export_sdf`; `kinforge.exporters.urdf.render_urdf`, `export_urdf` | `render` and `build` call these |
| `kinforge.parser.validator.validate_document`, `load_and_validate` | deprecated: they now read every schema version and raise a `DeprecationWarning`; use `load`. A document with no `version` now gives `KF102` (it gave `KF103`) |

The [notebooks](../notebooks/README.md) use this API step by step, and open in
Colab.
