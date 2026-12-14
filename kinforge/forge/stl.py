"""Read STL files, ASCII and binary, with the standard library only.

A binary file is recognised by its size, ``84 + 50 * count``, and not by the
word ``solid`` that some binary writers also put in the header.
"""

from __future__ import annotations

import io
import struct
from math import isfinite
from pathlib import Path

from kinforge.errors import Diagnostic, SchemaValidationError

Vec3 = tuple[float, float, float]
Triangle = tuple[Vec3, Vec3, Vec3]

MAX_BYTES = 256 * 1024 * 1024
MAX_TRIANGLES = 2_000_000
MAX_LINE = 4096  # characters in one line of an ASCII STL


def _error(path: str, message: str) -> SchemaValidationError:
    return SchemaValidationError(diagnostics=(Diagnostic(path, "KF101", message),))


def _binary(data: bytes, name: str) -> list[Triangle]:
    triangles: list[Triangle] = []
    for index, row in enumerate(struct.iter_unpack("<12fH", data[84:])):
        values = row[3:12]  # the stored normal is ignored
        if not all(isfinite(v) for v in values):
            raise _error(name, f"Triangle {index} has a NaN or infinite coordinate")
        triangles.append(
            (values[0:3], values[3:6], values[6:9])  # type: ignore[arg-type]
        )
    return triangles


def _ascii(data: bytes, name: str) -> list[Triangle]:
    """Parse ASCII STL one line at a time, so memory stays near the size of the result."""
    stream = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline=None)
    vertices: list[Vec3] = []
    seen_solid = False
    number = 0
    try:
        while True:
            line = stream.readline(MAX_LINE)
            if not line:
                break
            number += 1
            if len(line) == MAX_LINE and not line.endswith("\n"):
                raise _error(
                    name, f"Line {number} is longer than {MAX_LINE} characters"
                )
            parts = line.split()
            if not parts:
                continue
            word = parts[0].lower()
            if not seen_solid:
                if word != "solid":
                    raise _error(
                        name,
                        "Not an STL file: the size does not match a binary STL and "
                        "it does not start with 'solid'",
                    )
                seen_solid = True
            elif word == "vertex":
                if len(parts) != 4:
                    raise _error(name, f"Vertex on line {number} needs three numbers")
                try:
                    x, y, z = (float(t) for t in parts[1:])
                except ValueError as exc:
                    raise _error(name, f"Bad vertex on line {number}: {exc}") from exc
                if not (isfinite(x) and isfinite(y) and isfinite(z)):
                    raise _error(
                        name,
                        f"Vertex on line {number} has a NaN or infinite value",
                    )
                vertices.append((x, y, z))
                if len(vertices) > 3 * MAX_TRIANGLES:
                    raise _error(name, f"More than {MAX_TRIANGLES} triangles")
    except UnicodeDecodeError as exc:
        raise _error(name, "Not an STL file: the text is not valid UTF-8") from exc
    if not seen_solid:
        raise _error(name, "Not an STL file: it is empty")
    if len(vertices) % 3:
        raise _error(name, f"{len(vertices)} vertices do not make whole triangles")
    return [
        (vertices[k], vertices[k + 1], vertices[k + 2])
        for k in range(0, len(vertices), 3)
    ]


def parse_stl(data: bytes, name: str = "stl") -> list[Triangle]:
    """The triangles of an STL file's bytes. Raises ``SchemaValidationError`` (KF101)."""
    if len(data) >= 84:
        (count,) = struct.unpack_from("<I", data, 80)
        if len(data) == 84 + 50 * count:
            if count > MAX_TRIANGLES:
                raise _error(
                    name, f"{count} triangles exceed the {MAX_TRIANGLES} limit"
                )
            triangles = _binary(data, name)
        elif data[:5].lower() != b"solid":
            raise _error(
                name,
                f"Not an STL file: {count} triangles need {84 + 50 * count} bytes "
                f"but the file has {len(data)}",
            )
        else:
            triangles = _ascii(data, name)
    else:
        triangles = _ascii(data, name)
    if not triangles:
        raise _error(name, "The STL file has no triangles")
    return triangles


def read_stl(path: str | Path) -> tuple[list[Triangle], bytes]:
    """Read an STL file and return its triangles and its bytes."""
    source = Path(path)
    try:
        size = source.stat().st_size
        if size > MAX_BYTES:
            raise _error(str(source), f"The file is larger than {MAX_BYTES} bytes")
        data = source.read_bytes()
    except OSError as exc:
        raise _error(str(source), f"Cannot read {source}: {exc}") from exc
    return parse_stl(data, source.name), data


def write_binary_stl(triangles: list[Triangle]) -> bytes:
    """Binary STL bytes for ``triangles``, with a fixed header (deterministic)."""
    header = b"kinforge forge".ljust(80, b" ")
    out = [header, struct.pack("<I", len(triangles))]
    for a, b, c in triangles:
        out.append(struct.pack("<12fH", 0.0, 0.0, 0.0, *a, *b, *c, 0))
    return b"".join(out)
