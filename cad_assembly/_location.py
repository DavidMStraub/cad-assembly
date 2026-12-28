"""Rigid placements: a rotation followed by a translation."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

Vector = tuple[float, float, float]
Row = tuple[float, float, float, float]

RIGID_TOLERANCE = 1e-6
"""How far a matrix may be from a rigid transform: rounding, not scale or shear."""

_IDENTITY: tuple[Row, Row, Row] = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
)


@dataclass(frozen=True)
class Location:
    """A rigid transform, which places a node in its parent's coordinates.

    ``Location()`` is the identity. ``parent * child`` applies ``child`` first,
    so a node's world location is the product of its ancestors' locations, from
    the root down. Scale, shear and mirroring are refused, as the protocol
    requires.
    """

    rows: tuple[Row, Row, Row] = _IDENTITY
    """The first three rows of the 4×4 matrix; the last is ``0, 0, 0, 1``."""

    def __post_init__(self) -> None:
        rows = tuple(tuple(float(x) for x in row) for row in self.rows)
        if len(rows) != 3 or any(len(row) != 4 for row in rows):
            raise ValueError("a Location needs three rows of four numbers")
        if not all(math.isfinite(x) for row in rows for x in row):
            raise ValueError("a Location must have finite entries")
        _check_rotation(rows)
        object.__setattr__(self, "rows", rows)

    @classmethod
    def translation(cls, x: float, y: float, z: float) -> Location:
        """Move by ``(x, y, z)``."""
        return cls(((1, 0, 0, x), (0, 1, 0, y), (0, 0, 1, z)))

    @classmethod
    def rotation(
        cls,
        axis: Sequence[float],
        angle: float,
        *,
        center: Sequence[float] = (0, 0, 0),
    ) -> Location:
        """Turn by ``angle`` degrees about ``axis`` through ``center``.

        Positive angles follow the right-hand rule.
        """
        x, y, z = _unit(axis, "axis")
        a = math.radians(angle)
        c, s, t = math.cos(a), math.sin(a), 1 - math.cos(a)
        turn = cls(
            (
                (t * x * x + c, t * x * y - s * z, t * x * z + s * y, 0),
                (t * x * y + s * z, t * y * y + c, t * y * z - s * x, 0),
                (t * x * z - s * y, t * y * z + s * x, t * z * z + c, 0),
            )
        )
        cx, cy, cz = _vector(center, "center")
        return cls.translation(cx, cy, cz) * turn * cls.translation(-cx, -cy, -cz)

    @classmethod
    def frame(
        cls,
        origin: Sequence[float],
        z_dir: Sequence[float],
        x_dir: Sequence[float] | None = None,
    ) -> Location:
        """The location that puts the world axes onto a frame.

        ``x_dir`` is made perpendicular to ``z_dir``. Without it, the world
        axis least aligned with ``z_dir`` is used, so the choice is repeatable.
        """
        z = _unit(z_dir, "z_dir")
        if x_dir is None:
            world = min(
                ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
                key=lambda axis: abs(_dot(axis, z)),
            )
            x_dir = world
        x0 = _vector(x_dir, "x_dir")
        along = _dot(x0, z)
        x = _unit(
            tuple(a - along * b for a, b in zip(x0, z, strict=True)),
            "x_dir across z_dir",
        )
        y = _cross(z, x)
        ox, oy, oz = _vector(origin, "origin")
        return cls(
            (
                (x[0], y[0], z[0], ox),
                (x[1], y[1], z[1], oy),
                (x[2], y[2], z[2], oz),
            )
        )

    @classmethod
    def from_matrix(cls, matrix: Sequence[Sequence[float]]) -> Location:
        """Read a 4×4 row-major matrix, as the protocol writes it."""
        if len(matrix) != 4 or any(len(row) != 4 for row in matrix):
            raise ValueError("a location matrix must be 4×4")
        last = [float(x) for x in matrix[3]]
        expected = (0.0, 0.0, 0.0, 1.0)
        if any(
            abs(a - b) > RIGID_TOLERANCE for a, b in zip(last, expected, strict=True)
        ):
            raise ValueError(f"a location's last row must be 0, 0, 0, 1, not {last}")
        r0, r1, r2 = (tuple(float(x) for x in row) for row in matrix[:3])
        return cls((r0, r1, r2))  # type: ignore[arg-type]

    def matrix(self) -> list[list[float]]:
        """The 4×4 row-major matrix, as the protocol writes it."""
        return [list(row) for row in self.rows] + [[0.0, 0.0, 0.0, 1.0]]

    @property
    def origin(self) -> Vector:
        """Where the local origin ends up."""
        return (self.rows[0][3], self.rows[1][3], self.rows[2][3])

    @property
    def x_dir(self) -> Vector:
        """Where the local x axis points."""
        return self._column(0)

    @property
    def y_dir(self) -> Vector:
        """Where the local y axis points."""
        return self._column(1)

    @property
    def z_dir(self) -> Vector:
        """Where the local z axis points."""
        return self._column(2)

    def _column(self, j: int) -> Vector:
        return (self.rows[0][j], self.rows[1][j], self.rows[2][j])

    def __mul__(self, other: Location) -> Location:
        if not isinstance(other, Location):
            return NotImplemented
        a, b = self.rows, other.rows
        rows = tuple(
            tuple(
                sum(a[i][k] * b[k][j] for k in range(3)) + (a[i][3] if j == 3 else 0.0)
                for j in range(4)
            )
            for i in range(3)
        )
        return Location(_rigid(rows))

    def inverse(self) -> Location:
        """The location that undoes this one."""
        r = _rigid(self.rows)
        t = (r[0][3], r[1][3], r[2][3])
        rows = tuple(
            tuple(r[j][i] for j in range(3)) + (-sum(r[j][i] * t[j] for j in range(3)),)
            for i in range(3)
        )
        return Location(rows)  # type: ignore[arg-type]

    def apply(self, point: Sequence[float]) -> Vector:
        """Where ``point`` ends up."""
        p = _vector(point, "point")
        x, y, z = (sum(row[k] * p[k] for k in range(3)) + row[3] for row in self.rows)
        return (x, y, z)

    def axis_angle(self) -> tuple[Vector, float]:
        """The rotation, as an axis through the origin and an angle in degrees.

        The angle is from -180 to 180, and the first component of the axis that
        isn't zero is positive. Without a rotation, the result is the z axis and 0.
        """
        r = _rigid(self.rows)
        x, y, z = r[2][1] - r[1][2], r[0][2] - r[2][0], r[1][0] - r[0][1]
        sine = math.sqrt(x * x + y * y + z * z)
        cosine = r[0][0] + r[1][1] + r[2][2] - 1
        angle = math.degrees(math.atan2(sine, cosine))
        if angle < 1e-9:
            return (0.0, 0.0, 1.0), 0.0
        if cosine < 0:
            # Near 180° the difference above vanishes. The symmetric part, which
            # is a multiple of axis·axisᵀ after this, gives the axis instead.
            c = cosine / 2
            k = max(range(3), key=lambda i: r[i][i])
            axis = _unit(
                [(r[i][k] + r[k][i]) / 2 - (c if i == k else 0) for i in range(3)],
                "axis",
            )
            if _dot(axis, (x, y, z)) < 0:
                angle = -angle
        else:
            axis = _unit((x / sine, y / sine, z / sine), "axis")
        if next(v for v in axis if abs(v) > 1e-9) < 0:
            axis = (-axis[0], -axis[1], -axis[2])
            angle = -angle
        # A half turn is the same both ways.
        return axis, 180.0 if angle < -180 + 1e-9 else angle

    def isclose(self, other: Location, tolerance: float = 1e-9) -> bool:
        """Whether every matrix entry is within ``tolerance`` of ``other``'s."""
        return all(
            abs(a - b) <= tolerance
            for ra, rb in zip(self.rows, other.rows, strict=True)
            for a, b in zip(ra, rb, strict=True)
        )

    def __repr__(self) -> str:
        """How to make this location, with rounded numbers."""
        found = []
        if any(abs(x) > 1e-9 for x in self.origin):
            found.append(f"Location.translation{numbers(self.origin)}")
        axis, angle = self.axis_angle()
        if angle:
            found.append(f"Location.rotation({numbers(axis)}, {angle:.6g})")
        return " * ".join(found) or "Location()"


def numbers(values: Sequence[float]) -> str:
    """Rounded, for reading: ``(70, 0, 0.333333)``."""
    return f"({', '.join(f'{round(v, 9) + 0.0:.6g}' for v in values)})"


def _rigid(rows: Sequence[Sequence[float]]) -> tuple[Row, Row, Row]:
    """The rows with their rotation made exact.

    Each location may be off by ``RIGID_TOLERANCE``. Without this, the errors
    of its factors would add up in a product until it is refused.
    """
    c0, c1 = (tuple(row[j] for row in rows) for j in (0, 1))
    x = _unit(c0, "x")
    along = _dot(c1, x)
    y = _unit(tuple(b - along * a for a, b in zip(x, c1, strict=True)), "y")
    z = _cross(x, y)
    r0, r1, r2 = ((x[i], y[i], z[i], rows[i][3]) for i in range(3))
    return (r0, r1, r2)


def _check_rotation(rows: tuple[tuple[float, ...], ...]) -> None:
    columns = [tuple(rows[i][j] for i in range(3)) for j in range(3)]
    for i in range(3):
        for j in range(3):
            expected = 1.0 if i == j else 0.0
            if abs(_dot(columns[i], columns[j]) - expected) > RIGID_TOLERANCE:
                raise ValueError(
                    "a Location must be rigid: a rotation and a translation, "
                    "without scale or shear"
                )
    if _dot(_cross(columns[0], columns[1]), columns[2]) < 0:
        raise ValueError("a Location must be rigid: it can't mirror")


def _vector(value: Sequence[float], what: str) -> Vector:
    if len(value) != 3:
        raise ValueError(f"{what} needs three numbers, not {len(value)}")
    x, y, z = (float(v) for v in value)
    if not all(math.isfinite(v) for v in (x, y, z)):
        raise ValueError(f"{what} must be finite")
    return (x, y, z)


def _unit(value: Sequence[float], what: str) -> Vector:
    x, y, z = _vector(value, what)
    length = math.sqrt(x * x + y * y + z * z)
    if length < RIGID_TOLERANCE:
        raise ValueError(f"{what} has no direction")
    return (x / length, y / length, z / length)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _cross(a: Sequence[float], b: Sequence[float]) -> Vector:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )
