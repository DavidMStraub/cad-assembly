from __future__ import annotations

import math

import pytest

from cad_assembly import Location


def close(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
    return all(math.isclose(x, y, abs_tol=1e-12) for x, y in zip(a, b, strict=True))


def test_identity() -> None:
    assert Location().apply((1, 2, 3)) == (1, 2, 3)
    assert repr(Location()) == "Location()"


def test_translation() -> None:
    assert Location.translation(1, 2, 3).apply((0, 0, 0)) == (1, 2, 3)
    assert Location.translation(1, 2, 3).origin == (1, 2, 3)


def test_rotation_follows_the_right_hand_rule() -> None:
    turn = Location.rotation((0, 0, 1), 90)
    assert close(turn.apply((1, 0, 0)), (0, 1, 0))


def test_rotation_about_a_center() -> None:
    turn = Location.rotation((0, 0, 1), 180, center=(1, 0, 0))
    assert close(turn.apply((0, 0, 0)), (2, 0, 0))


def test_composition_applies_the_right_factor_first() -> None:
    move = Location.translation(10, 0, 0)
    turn = Location.rotation((0, 0, 1), 90)
    assert close((move * turn).apply((1, 0, 0)), (10, 1, 0))
    assert close((turn * move).apply((1, 0, 0)), (0, 11, 0))


def test_inverse() -> None:
    loc = Location.rotation((1, 1, 0), 33, center=(4, 5, 6)) * Location.translation(
        1, 2, 3
    )
    assert (loc * loc.inverse()).isclose(Location())
    assert (loc.inverse() * loc).isclose(Location())


def test_rounding_errors_do_not_add_up() -> None:
    e = 4e-7
    off = Location(((1 + e, 0, 0, 1), (e, 1, 0, 0), (0, 0, 1 - e, 0)))
    product = off
    for _ in range(100):
        product = product * off
    assert product.isclose(Location.translation(101, 0, 0), 5e-3)
    assert (off * off.inverse()).isclose(Location(), 2e-6)


def test_frame_puts_the_axes_onto_it() -> None:
    frame = Location.frame((1, 2, 3), z_dir=(1, 0, 0), x_dir=(0, 1, 0))
    assert close(frame.apply((0, 0, 0)), (1, 2, 3))
    assert close(frame.apply((0, 0, 1)), (2, 2, 3))
    assert close(frame.apply((1, 0, 0)), (1, 3, 3))
    assert close(frame.apply((0, 1, 0)), (1, 2, 4))


def test_frame_makes_x_perpendicular_and_has_a_default() -> None:
    tilted = Location.frame((0, 0, 0), z_dir=(0, 0, 1), x_dir=(1, 0, 1))
    assert close(tilted.apply((1, 0, 0)), (1, 0, 0))
    assert Location.frame((0, 0, 0), z_dir=(0, 0, 2)).isclose(Location())


def test_frame_refuses_x_along_z() -> None:
    with pytest.raises(ValueError, match="x_dir across z_dir"):
        Location.frame((0, 0, 0), z_dir=(0, 0, 1), x_dir=(0, 0, 3))


def test_matrix_round_trip() -> None:
    loc = Location.rotation((1, 2, 3), 17) * Location.translation(4, 5, 6)
    assert Location.from_matrix(loc.matrix()) == loc
    assert loc.matrix()[3] == [0, 0, 0, 1]


@pytest.mark.parametrize(
    "rows, message",
    [
        (((2, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0)), "rigid"),
        (((1, 0.5, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0)), "rigid"),
        (((-1, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0)), "mirror"),
        (((1, 0, 0, math.nan), (0, 1, 0, 0), (0, 0, 1, 0)), "finite"),
    ],
)
def test_refuses_what_is_not_rigid(rows: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        Location(rows)  # type: ignore[arg-type]


def test_from_matrix_refuses_a_projective_row() -> None:
    with pytest.raises(ValueError, match="last row"):
        Location.from_matrix([[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 1, 1]])


def test_directions_give_the_frame_again() -> None:
    loc = Location.frame((1, 2, 3), z_dir=(1, 1, 0), x_dir=(0, 0, 2))
    assert loc.x_dir == pytest.approx((0, 0, 1))
    assert loc.y_dir == pytest.approx((0.5**0.5, -(0.5**0.5), 0))
    assert loc.z_dir == pytest.approx((0.5**0.5, 0.5**0.5, 0))
    assert Location.frame(loc.origin, loc.z_dir, loc.x_dir).isclose(loc)
