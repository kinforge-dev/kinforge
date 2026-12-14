"""Small meshes that Kinforge generates itself, so there is nothing to license.

Each is a deterministic closed surface made by the code below. They are written as
binary STL and follow the same path as a mesh the user brings.
"""

from __future__ import annotations

from math import cos, pi, sin

from kinforge.forge.stl import Triangle, Vec3, write_binary_stl


def _cube() -> list[Triangle]:
    h = 0.05
    v = [(x * h, y * h, z * h) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    faces = [
        (0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
        (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3),
    ]  # fmt: skip
    return [(v[a], v[b], v[c]) for a, b, c in faces]


def _cylinder() -> list[Triangle]:
    radius, half, facets = 0.05, 0.1, 128
    ring = [
        (radius * cos(2 * pi * k / facets), radius * sin(2 * pi * k / facets))
        for k in range(facets)
    ]
    out: list[Triangle] = []
    for k in range(facets):
        (x0, y0), (x1, y1) = ring[k], ring[(k + 1) % facets]
        out.append(((x0, y0, -half), (x1, y1, -half), (x1, y1, half)))
        out.append(((x0, y0, -half), (x1, y1, half), (x0, y0, half)))
        out.append(((0.0, 0.0, half), (x0, y0, half), (x1, y1, half)))
        out.append(((0.0, 0.0, -half), (x1, y1, -half), (x0, y0, -half)))
    return out


def _sphere() -> list[Triangle]:
    t = (1 + 5**0.5) / 2
    corners = [
        (-1, t, 0), (1, t, 0), (-1, -t, 0), (1, -t, 0), (0, -1, t), (0, 1, t),
        (0, -1, -t), (0, 1, -t), (t, 0, -1), (t, 0, 1), (-t, 0, -1), (-t, 0, 1),
    ]  # fmt: skip
    faces = [
        (0, 11, 5), (0, 5, 1), (0, 1, 7), (0, 7, 10), (0, 10, 11), (1, 5, 9),
        (5, 11, 4), (11, 10, 2), (10, 7, 6), (7, 1, 8), (3, 9, 4), (3, 4, 2),
        (3, 2, 6), (3, 6, 8), (3, 8, 9), (4, 9, 5), (2, 4, 11), (6, 2, 10),
        (8, 6, 7), (9, 8, 1),
    ]  # fmt: skip

    def unit(p: Vec3) -> Vec3:
        n = (p[0] ** 2 + p[1] ** 2 + p[2] ** 2) ** 0.5
        return (p[0] / n, p[1] / n, p[2] / n)

    def mid(a: Vec3, b: Vec3) -> Vec3:
        return unit(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2))

    triangles = [
        (unit(corners[a]), unit(corners[b]), unit(corners[c])) for a, b, c in faces
    ]
    for _ in range(3):
        refined = []
        for a, b, c in triangles:
            ab, bc, ca = mid(a, b), mid(b, c), mid(c, a)
            refined += [(a, ab, ca), (b, bc, ab), (c, ca, bc), (ab, bc, ca)]
        triangles = refined
    radius = 0.05
    return [
        tuple((x * radius, y * radius, z * radius) for x, y, z in t)  # type: ignore[misc]
        for t in triangles
    ]


def _bracket() -> list[Triangle]:
    profile = [
        (0.0, 0.0),
        (0.08, 0.0),
        (0.08, 0.02),
        (0.02, 0.02),
        (0.02, 0.08),
        (0.0, 0.08),
    ]
    depth = 0.03
    out: list[Triangle] = []
    for i in range(1, len(profile) - 1):  # the L is star-shaped from its first corner
        a, b, c = profile[0], profile[i], profile[i + 1]
        out.append(((*a, depth), (*b, depth), (*c, depth)))
        out.append(((*a, 0.0), (*c, 0.0), (*b, 0.0)))
    for p, q in zip(profile, profile[1:] + profile[:1], strict=True):
        out.append(((*p, 0.0), (*q, 0.0), (*q, depth)))
        out.append(((*p, 0.0), (*q, depth), (*p, depth)))
    return out


BUILTINS = {
    "cube": ("A cube, 0.1 m on a side, centred on the origin", _cube),
    "cylinder": (
        "A cylinder, radius 0.05 m and height 0.2 m, axis +Z, 128 facets",
        _cylinder,
    ),
    "sphere": ("A sphere, radius 0.05 m, from a subdivided icosahedron", _sphere),
    "bracket": (
        "An L-shaped bracket, 0.08 m legs, 0.02 m thick and 0.03 m deep",
        _bracket,
    ),
}


def names() -> tuple[str, ...]:
    return tuple(sorted(BUILTINS))


def description(name: str) -> str:
    return BUILTINS[name][0]


def triangles(name: str) -> list[Triangle]:
    return BUILTINS[name][1]()


def stl_bytes(name: str) -> bytes:
    return write_binary_stl(triangles(name))
