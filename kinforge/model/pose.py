"""Local-to-parent rigid transforms. See docs/transforms.md for conventions."""

from __future__ import annotations

from dataclasses import dataclass
from math import atan2, cos, hypot, sin

from kinforge.model.numeric import check_vector

Vec3 = tuple[float, float, float]
Matrix3 = tuple[Vec3, Vec3, Vec3]
ZERO: Vec3 = (0.0, 0.0, 0.0)
IDENTITY: Matrix3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


@dataclass(frozen=True)
class Pose:
    """Authored fields retain omitted values for legacy XML serialization."""

    xyz: Vec3 | None = None
    rpy: Vec3 | None = None

    def __post_init__(self) -> None:
        if self.xyz is not None:
            object.__setattr__(self, "xyz", tuple(self.xyz))
        if self.rpy is not None:
            object.__setattr__(self, "rpy", tuple(self.rpy))


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _transpose(matrix: Matrix3) -> Matrix3:
    a, b, c = matrix
    return (a[0], b[0], c[0]), (a[1], b[1], c[1]), (a[2], b[2], c[2])


def _rotate(matrix: Matrix3, v: Vec3) -> Vec3:
    a, b, c = matrix
    return _dot(a, v), _dot(b, v), _dot(c, v)


def _check_rotation(matrix: Matrix3) -> None:
    if len(matrix) != 3:
        raise ValueError("rotation requires three rows")
    for row in matrix:
        check_vector(row, "rotation row")
    for i, row in enumerate(matrix):
        for j, other in enumerate(matrix):
            if abs(_dot(row, other) - IDENTITY[i][j]) > 1e-9:
                raise ValueError("rotation rows must be orthonormal")
    (a, b, c), (d, e, f), third = matrix
    cross = (b * f - c * e, c * d - a * f, a * e - b * d)
    if _dot(cross, third) < 0:
        raise ValueError("rotation must be right-handed")


@dataclass(frozen=True)
class Transform:
    """Active rotation and translation acting on column vectors."""

    rotation: Matrix3 = IDENTITY
    translation: Vec3 = ZERO

    def __post_init__(self) -> None:
        check_vector(self.translation, "translation")
        _check_rotation(self.rotation)
        object.__setattr__(self, "rotation", tuple(tuple(row) for row in self.rotation))
        object.__setattr__(self, "translation", tuple(self.translation))

    @classmethod
    def from_pose(cls, pose: Pose | None) -> Transform:
        """Convert fixed-axis roll, pitch and yaw to Rz @ Ry @ Rx."""
        if pose is None:
            return cls()
        check_vector(pose.rpy, "rpy")
        roll, pitch, yaw = pose.rpy if pose.rpy is not None else ZERO
        cr, sr = cos(roll), sin(roll)
        cp, sp = cos(pitch), sin(pitch)
        cy, sy = cos(yaw), sin(yaw)
        return cls(
            (
                (cy * cp, cy * sp * sr - sy * cr, cy * sp * cr + sy * sr),
                (sy * cp, sy * sp * sr + cy * cr, sy * sp * cr - cy * sr),
                (-sp, cp * sr, cp * cr),
            ),
            pose.xyz if pose.xyz is not None else ZERO,
        )

    def to_rpy(self) -> Vec3:
        """Return fixed-axis roll, pitch and yaw, the inverse of ``from_pose``.

        Pitch lies in [-pi/2, pi/2]. At the gimbal poles roll and yaw are not
        separable, so roll is reported as zero and yaw carries the rotation.
        """
        r = self.rotation
        cos_pitch = hypot(r[0][0], r[1][0])
        pitch = atan2(-r[2][0], cos_pitch)
        if cos_pitch < 1e-9:
            return 0.0, pitch, atan2(-r[0][1], r[1][1])
        return atan2(r[2][1], r[2][2]), pitch, atan2(r[1][0], r[0][0])

    def to_pose(self) -> Pose:
        """A ``Pose`` with this translation and ``to_rpy``, so ``from_pose`` inverts it."""
        return Pose(xyz=self.translation, rpy=self.to_rpy())

    def apply_direction(self, direction: Vec3) -> Vec3:
        check_vector(direction, "direction")
        return _rotate(self.rotation, direction)

    def apply_point(self, point: Vec3) -> Vec3:
        x, y, z = self.apply_direction(point)
        tx, ty, tz = self.translation
        return x + tx, y + ty, z + tz

    def compose(self, local: Transform) -> Transform:
        """Apply local first, then self."""
        a, b, c = _transpose(local.rotation)
        columns = (
            _rotate(self.rotation, a),
            _rotate(self.rotation, b),
            _rotate(self.rotation, c),
        )
        return Transform(_transpose(columns), self.apply_point(local.translation))

    def inverse(self) -> Transform:
        rotation = _transpose(self.rotation)
        x, y, z = self.translation
        return Transform(rotation, _rotate(rotation, (-x, -y, -z)))
