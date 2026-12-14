# Python API

Use Kinforge from Python to validate JSON models, compile them, and export SDF
or URDF.

```python
import kinforge

document = kinforge.load("examples/simple_arm.json")
model = kinforge.compile(document)
xml = kinforge.render(model, target="urdf", robot_name="arm")

kinforge.build("examples/dual_arm.json", "out/cell.sdf")
```

- `load(path)` accepts a string or path-like object and validates either schema
  version, `0.1` or `1.0`.
- `compile(document)` returns the compiled model.
- `render(model, target="sdf")` returns UTF-8 XML bytes. SDF accepts
  `world_name` for multi-instance models. URDF accepts `robot_name`, which
  defaults to `"robot"`, and `instance`, which selects the one robot a URDF
  holds. A model with several instances raises `ExportError` (`KF402`)
  without `instance`.
- `build(path, out, instance=None)` selects the format from the `.sdf` or `.urdf` extension
  and returns `None`. URDF uses the output filename stem as the robot name.
  Each instance with initial joint state gets a sibling
  `<stem>.<instance>.joint_states.json` file.

Catch `SchemaValidationError`, `CompileError`, or `ExportError` for failures
during validation, compilation, or export. Catch their base class,
`KinforgeError`, to handle errors across phases. When available, the
`diagnostics` tuple contains `Diagnostic` records with machine-readable codes
and JSON pointers. See [Diagnostics](diagnostics.md).

The [notebooks](../notebooks/README.md) use this API step by step, and open in
Colab.

## Stability

The supported package-level API is `load`, `compile`, `render`, `build`,
`KinforgeError`, `SchemaValidationError`, `CompileError`, `ExportError`,
`Diagnostic`, and `__version__`. These names are listed in `kinforge.__all__`.
`__version__` reads the installed package metadata and falls back to
`0+unknown` when metadata is unavailable.
