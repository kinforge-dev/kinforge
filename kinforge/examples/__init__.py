"""The example models, packaged so they work after ``pip install`` without a clone.

``kinforge example NAME --out DIR`` copies one of them. From Python::

    from kinforge import examples

    examples.names()                       # ('complex_arm', 'dual_arm', ...)
    text = examples.read("industrial_arm")  # the JSON document as text
    examples.copy("industrial_arm", "work")  # writes work/industrial_arm.json

The files are byte-for-byte copies of ``examples/`` in the repository (a test
keeps them equal). An example that references component files brings them
along, in the same relative place.
"""

from __future__ import annotations

from importlib import resources
from os import PathLike
from pathlib import Path

from kinforge.errors import ExportError
from kinforge.exporters.artifacts import write_artifacts

_EXAMPLES = {
    "complex_arm": "A seven-link arm with boxes and cylinders (version 0.1)",
    "conveyor_line": "Three copies of a roller conveyor with eleven rollers, repeated (1.1)",
    "conveyor_cell": "An infeed and a shorter, wider outfeed mated end to end (1.1)",
    "conveyor_component": "Two placements of a local conveyor component file (1.1)",
    "external_models": "An arm beside two placed copies of an SDF crate and an SDF rack (1.1)",
    "dual_arm": "Two arms, one assembly, two placements, the demo workcell (1.0)",
    "industrial_arm": "A six-joint arm with limits, a tool frame and defaults (1.0)",
    "simple_arm": "A minimal two-link arm, the smallest useful document (0.1)",
    "warehouse_world": "A floor, shelves and carts, with sensor frames (1.0)",
    "warehouse_world_static": "The warehouse with static placements (1.1)",
}


def names() -> tuple[str, ...]:
    """The example names, sorted."""
    return tuple(sorted(_EXAMPLES))


def summary(name: str) -> str:
    """One line about an example."""
    return _EXAMPLES[_known(name)]


def _known(name: str) -> str:
    if name not in _EXAMPLES:
        raise KeyError(f"Unknown example {name!r}; choose one of {', '.join(names())}")
    return name


_EXTRA = {
    "external_models": (
        "models/crate.sdf",
        "models/pallet_rack/model.sdf",
        "models/pallet_rack/model.config",
    ),
    "conveyor_component": ("parts/conveyor.component.json",),
    "conveyor_cell": ("parts/parametric_conveyor.component.json",),
    "conveyor_line": ("parts/roller_conveyor.component.json",),
}


def filename(name: str) -> str:
    """The document ``copy`` writes into the target folder."""
    return f"{_known(name)}.json"


def files(name: str) -> tuple[str, ...]:
    """Everything ``copy`` writes, relative to the target folder, document first."""
    return (filename(name), *_EXTRA.get(name, ()))


def read(name: str) -> str:
    """The text of the example's JSON document."""
    return resources.files(__name__).joinpath(filename(name)).read_text("utf-8")


def copy(
    name: str, directory: str | PathLike[str] = ".", *, force: bool = False
) -> list[Path]:
    """Write the example into ``directory`` and return the paths written.

    Nothing is written when any target exists, unless ``force`` is true (an
    ``ExportError`` otherwise). Each folder is written atomically, component
    files before the document that uses them.
    """
    target = Path(directory)
    if target.exists() and not target.is_dir():
        raise ExportError(f"{target} exists and is not a directory")
    source = resources.files(__name__)
    wanted = {target / rel: source.joinpath(rel).read_bytes() for rel in files(name)}
    existing = sorted(str(path) for path in wanted if path.exists())
    if existing and not force:
        raise ExportError(
            f"Refusing to overwrite {', '.join(existing)}; use --force to replace"
        )
    folders: dict[Path, dict[Path, bytes]] = {}
    for path, data in wanted.items():
        folders.setdefault(path.parent, {})[path] = data
    for group in reversed(folders.values()):  # parts first, the document last
        write_artifacts(group)
    return list(wanted)


__all__ = ["copy", "filename", "files", "names", "read", "summary"]
