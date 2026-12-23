from __future__ import annotations

import math
from html.parser import HTMLParser

import pytest
from conftest import Part

from cad_assembly import Location, Node, Product, node

move = Location.translation


def car() -> Node:
    wheel = Part("wheel")
    upright = Location.rotation((1, 0, 0), 90)
    axle = node(
        name="axle",
        product=Product(number="A-100", revision="B"),
        children=[
            node(wheel, name="left", location=move(0, -45, 0) * upright),
            node(wheel, name="right", location=move(0, 55, 0) * upright),
        ],
    )
    return node(
        name="car",
        color="#336699",
        children=[
            node(Part("body"), name="body"),
            node(axle, name="front", location=move(70, 0, 0)),
            node(axle, name="rear", location=move(-70, 0, 0), color=(0, 0, 0, 0.5)),
        ],
    )


def test_text() -> None:
    assert (
        str(car())
        == """\
car  #336699
├─ body
├─ front → axle  [A-100 rev B]  at (70, 0, 0)
│  ├─ left  at (0, -45, 0)  turned 90° about x
│  └─ right  at (0, 55, 0)  turned 90° about x
└─ rear → axle  [A-100 rev B]  at (-70, 0, 0)  #00000080
   └─ (as above)"""
    )
    assert repr(car()) == "Node(name='car', children=3)"


def test_long_and_odd_trees_stay_readable() -> None:
    pin = Part("pin")
    lines = str(node(children=[node(pin) for _ in range(60)])).splitlines()
    assert lines[0] == "(unnamed)"
    assert len(lines) == 52
    assert lines[-1] == "└─ … 10 more"
    assert str(node(pin, name="a\nb")) == r"'a\nb'"


class Checker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.text = ""

    def handle_starttag(self, tag: str, attrs: object) -> None:
        self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag

    def handle_data(self, data: str) -> None:
        self.text += data


def test_html() -> None:
    made = node(name="<script>&", children=[car()])._repr_html_()
    assert "<script>" not in made
    checker = Checker()
    checker.feed(made)
    assert checker.open == []
    assert "<script>&" in checker.text
    assert "front → axle [A-100 rev B]  at (70, 0, 0)" in checker.text
    # The body has the car's colour.
    assert made.count("background:#336699") == 5


@pytest.mark.parametrize(
    "location, expected",
    [
        (Location(), "Location()"),
        (move(1, -2.5, 1 / 3), "Location.translation(1, -2.5, 0.333333)"),
        (Location.rotation((0, 0, 1), -90), "Location.rotation((0, 0, 1), -90)"),
        (Location.rotation((0, 0, -2), 30), "Location.rotation((0, 0, 1), -30)"),
        (Location.rotation((0, -1, 0), 180), "Location.rotation((0, 1, 0), 180)"),
        (
            move(1, 0, 0) * Location.rotation((1, 0, 0), 45),
            "Location.translation(1, 0, 0) * Location.rotation((1, 0, 0), 45)",
        ),
    ],
)
def test_location_repr(location: Location, expected: str) -> None:
    assert repr(location) == expected


@pytest.mark.parametrize("angle", [1e-6, 1, 90, 120, 179, 179.999999, 180, 181, 359])
@pytest.mark.parametrize("axis", [(1, 0, 0), (0, -1, 0), (1, 2, -3), (-1, 1e-3, 5)])
def test_axis_and_angle_rebuild_the_rotation(
    axis: tuple[float, float, float], angle: float
) -> None:
    turn = Location.rotation(axis, angle)
    found, degrees = turn.axis_angle()
    assert -180 < degrees <= 180
    assert math.hypot(*found) == pytest.approx(1)
    assert Location.rotation(found, degrees).isclose(turn, 1e-9)
    # What repr gives is code.
    assert eval(repr(turn), {"Location": Location}).isclose(turn, 1e-4)
