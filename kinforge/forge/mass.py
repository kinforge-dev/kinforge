"""Volume, centre of mass and inertia of a closed triangle mesh.

Each triangle ``(a, b, c)`` with the origin as apex is a tetrahedron whose signed
volume is ``a . (b x c) / 6``; summing them integrates over the solid, with the
second moments ``V / 20 * (a aT + b bT + c cT + s sT)`` for ``s = a + b + c``.
The sums run about the bounding-box centre to limit cancellation.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from math import dist

from kinforge.forge.stl import Triangle, Vec3

Matrix3 = tuple[Vec3, Vec3, Vec3]


@dataclass(frozen=True)
class Box:
    low: Vec3
    high: Vec3

    @property
    def size(self) -> Vec3:
        return (
            self.high[0] - self.low[0],
            self.high[1] - self.low[1],
            self.high[2] - self.low[2],
        )

    @property
    def center(self) -> Vec3:
        return (
            (self.low[0] + self.high[0]) / 2,
            (self.low[1] + self.high[1]) / 2,
            (self.low[2] + self.high[2]) / 2,
        )

    @property
    def volume(self) -> float:
        x, y, z = self.size
        return x * y * z


@dataclass(frozen=True)
class Solid:
    """What the integration found: the mesh is closed, or it is not."""

    box: Box
    closed: bool
    flipped: bool  # the mesh was wound inward and its sign was corrected
    volume: float  # of the solid when closed, else of the bounding box
    center: Vec3  # centre of mass
    # integral of x xT over the solid about the centre of mass
    moments: Matrix3
    reason: str = ""  # why a closed solid could not be used


def bounding_box(triangles: list[Triangle]) -> Box:
    points = [p for t in triangles for p in t]
    low = (
        min(p[0] for p in points),
        min(p[1] for p in points),
        min(p[2] for p in points),
    )
    high = (
        max(p[0] for p in points),
        max(p[1] for p in points),
        max(p[2] for p in points),
    )
    return Box(low, high)


def _weld(triangles: list[Triangle], box: Box) -> list[tuple[int, int, int]]:
    """Faces as vertex indices, equal points merged; degenerate faces dropped."""
    tolerance = 1e-9 * max(dist(box.low, box.high), 1e-300)
    index: dict[tuple[int, int, int], int] = {}
    faces = []
    for triangle in triangles:
        ids = []
        for x, y, z in triangle:
            key = (
                round(x / tolerance),
                round(y / tolerance),
                round(z / tolerance),
            )
            ids.append(index.setdefault(key, len(index)))
        if len(set(ids)) == 3:
            faces.append((ids[0], ids[1], ids[2]))
    return faces


def _is_closed(faces: list[tuple[int, int, int]]) -> bool:
    """Every edge is used once in each direction: a consistently wound closed surface."""
    directed: Counter[tuple[int, int]] = Counter()
    for a, b, c in faces:
        directed[(a, b)] += 1
        directed[(b, c)] += 1
        directed[(c, a)] += 1
    return bool(faces) and all(
        count == 1 and directed.get((v, u)) == 1 for (u, v), count in directed.items()
    )


def box_solid(box: Box, reason: str) -> Solid:
    """The bounding box as a uniform solid, standing in for a mesh that is not usable."""
    x, y, z = box.size
    v = box.volume
    moments = (
        (x * x / 12 * v, 0.0, 0.0),
        (0.0, y * y / 12 * v, 0.0),
        (0.0, 0.0, z * z / 12 * v),
    )
    return Solid(box, False, False, box.volume, box.center, moments, reason)


def analyse(triangles: list[Triangle]) -> Solid:
    """Integrate a mesh; fall back to its bounding box when it is not a closed solid."""
    box = bounding_box(triangles)
    if min(box.size) <= 0:
        raise ValueError("The mesh is flat: it has no extent along one axis")
    faces = _weld(triangles, box)
    if not _is_closed(faces):
        return box_solid(
            box, "the surface is open, non-manifold or inconsistently wound"
        )
    cx, cy, cz = box.center
    volume = 0.0
    centroid = [0.0, 0.0, 0.0]
    second = [[0.0] * 3 for _ in range(3)]
    for triangle in triangles:
        (ax, ay, az), (bx, by, bz), (qx, qy, qz) = (
            (p[0] - cx, p[1] - cy, p[2] - cz) for p in triangle
        )
        v = (
            ax * (by * qz - bz * qy)
            - ay * (bx * qz - bz * qx)
            + az * (bx * qy - by * qx)
        ) / 6
        a = (ax, ay, az)
        b = (bx, by, bz)
        c = (qx, qy, qz)
        s = (ax + bx + qx, ay + by + qy, az + bz + qz)
        volume += v
        for i in range(3):
            centroid[i] += v * s[i] / 4
            for j in range(3):
                second[i][j] += (
                    v / 20 * (a[i] * a[j] + b[i] * b[j] + c[i] * c[j] + s[i] * s[j])
                )
    flipped = volume < 0
    if flipped:
        volume = -volume
        centroid = [-v for v in centroid]
        second = [[-v for v in row] for row in second]
    if volume <= 1e-12 * box.volume:
        return box_solid(box, "the enclosed volume is zero")
    com = [centroid[i] / volume for i in range(3)]
    about_com = tuple(
        tuple(second[i][j] - volume * com[i] * com[j] for j in range(3))
        for i in range(3)
    )
    return Solid(
        box,
        True,
        flipped,
        volume,
        (com[0] + cx, com[1] + cy, com[2] + cz),
        about_com,  # type: ignore[arg-type]
    )


def inertia(
    solid: Solid, mass: float
) -> tuple[float, float, float, float, float, float]:
    """``ixx, iyy, izz, ixy, ixz, iyz`` about the centre of mass, in body axes."""
    scale = mass / solid.volume
    m = solid.moments
    trace = m[0][0] + m[1][1] + m[2][2]
    return (
        scale * (trace - m[0][0]),
        scale * (trace - m[1][1]),
        scale * (trace - m[2][2]),
        -scale * m[0][1],
        -scale * m[0][2],
        -scale * m[1][2],
    )
