from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from conftest import Part

from cad_assembly import Location, Product, color, node, walk


def test_colors() -> None:
    assert color("#ff0000") == (1, 0, 0, 1)
    assert color("#00000080") == (0, 0, 0, 128 / 255)
    assert color("Orange") == color("#ffa500")
    assert color((0.5, 0.5, 0.5)) == (0.5, 0.5, 0.5, 1)
    for bad in ("red-ish", "#12345", (1, 2, 3), (0.1, 0.2)):
        with pytest.raises(ValueError):
            color(bad)


def test_node_reads_colors() -> None:
    assert node(color="blue").color == (0, 0, 1, 1)


def test_paths() -> None:
    wheel = Part("wheel")
    car = node(
        name="car",
        children=[node(name="axle", children=[node(wheel, name="left")])],
    )
    assert (car / "axle" / "left").part is wheel
    with pytest.raises(KeyError, match="'axle'"):
        car / "wheel"


def test_paths_go_into_subassemblies() -> None:
    left = node(Part("wheel"), name="left")
    axle = node(name="axle", children=[left])
    car = node(name="car", children=[node(axle, name="front")])
    assert car / "front" / "left" is left
    (placed,) = walk(car)
    found = car
    for name in placed.path[1:]:
        assert name is not None
        found = found / name
    assert found is left
    with pytest.raises(KeyError, match="'axle', 'left'"):
        car / "front" / "right"


def test_siblings_need_different_names() -> None:
    with pytest.raises(ValueError, match="'a'"):
        node(children=[node(name="a"), node(name="a")])
    node(children=[node(), node()])  # unnamed siblings are fine


def test_parts_must_be_producers() -> None:
    with pytest.raises(TypeError, match="__cad_interface__"):
        node(object())


def test_nodes_are_values() -> None:
    a = node(name="a")
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.name = "b"  # type: ignore[misc]
    b = dataclasses.replace(a, name="b")
    assert (a.name, b.name) == ("a", "b")
    with pytest.raises(ValueError, match="siblings"):
        dataclasses.replace(node(children=[a]), children=(a, a))


def test_walk_places_and_colours_every_part() -> None:
    wheel = Part("wheel")
    axle = node(
        name="axle",
        color="red",
        children=[
            node(wheel, name="left", location=Location.translation(0, -1, 0)),
            node(
                wheel,
                name="right",
                location=Location.translation(0, 1, 0),
                color="blue",
            ),
        ],
    )
    car = node(
        name="car",
        children=[
            node(axle, name="front", location=Location.translation(10, 0, 0)),
            node(axle, name="rear"),
        ],
    )
    placed = list(walk(car))
    assert [p.path for p in placed] == [
        ("car", "front", "axle", "left"),
        ("car", "front", "axle", "right"),
        ("car", "rear", "axle", "left"),
        ("car", "rear", "axle", "right"),
    ]
    assert [p.location.origin for p in placed] == [
        (10, -1, 0),
        (10, 1, 0),
        (0, -1, 0),
        (0, 1, 0),
    ]
    red, blue = color("red"), color("blue")
    assert [p.color for p in placed] == [red, blue, red, blue]
    assert all(p.part is wheel for p in placed)


def test_product_data_is_a_value() -> None:
    a = Product(number="1", properties={"mass": 1.5})
    b = Product(number="1", properties={"mass": 1.5})
    assert a == b and hash(a) == hash(b)
    assert a != dataclasses.replace(a, revision="B")
    with pytest.raises(TypeError):
        a.properties["mass"] = 2  # type: ignore[index]


@pytest.mark.parametrize(
    "fields, error",
    [
        ({"number": 12}, TypeError),
        ({"number": ""}, ValueError),
        ({"properties": {"a": None}}, TypeError),
        ({"properties": {"a": float("nan")}}, ValueError),
        ({"properties": {"": 1}}, ValueError),
    ],
)
def test_product_data_is_checked(
    fields: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        Product(**fields)
    with pytest.raises(TypeError, match="Product"):
        node(product="M8")  # type: ignore[arg-type]
