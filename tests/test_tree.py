from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from conftest import Part

from cad_assembly import Location, Node, Product, color, node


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


def car() -> Node:
    axle = node(
        name="axle",
        product=Product(number="A-1"),
        children=[node(Part("wheel"), name="left"), node(Part("wheel"), name="right")],
    )
    return node(
        name="car", children=[node(axle, name="front"), node(axle, name="rear")]
    )


def test_paths() -> None:
    tree = car()
    left = tree["front/left"]
    assert left is tree["front"]["left"] is tree["front", "left"] is tree["front", 0]
    assert tree[""] is tree[()] is tree
    assert "front/left" in tree and "front/middle" not in tree
    with pytest.raises(KeyError, match="'left', 'right'"):
        tree["front/middle"]
    with pytest.raises(KeyError, match="no child 2"):
        tree["front", 2]
    with pytest.raises(TypeError, match="path"):
        tree[0]  # type: ignore[index]
    with pytest.raises(TypeError):
        list(tree)  # type: ignore[call-overload]
    slash = node(children=[node(name="M8/20")])
    assert slash["M8/20",].name == "M8/20"


def test_paths_of_walk_find_the_nodes() -> None:
    unnamed = node(name="top", children=[node(Part("a")), node(car(), name="b")])
    placed = list(unnamed.walk())
    assert [p.path for p in placed][:2] == [(0,), ("b", "front", "left")]
    assert all(unnamed[p.path] is p.node for p in placed)


def test_placing_a_node() -> None:
    move = Location.translation
    inner = node(Part("pin"), name="pin", color="red", location=move(1, 0, 0))
    a = node(inner, name="a", location=move(0, 2, 0))
    assert a.part is inner.part and a.source is inner
    assert a.location.origin == (1, 2, 0)
    assert a.color == (1, 0, 0, 1)
    assert node(inner, color="blue").color == (0, 0, 1, 1)
    front = car()["front"]
    assert [child.name for child in front.children] == ["left", "right"]
    assert front.source is not None and front.source.name == "axle"
    assert front.product == Product(number="A-1")
    with pytest.raises(ValueError, match="children"):
        node(inner, children=[node()])
    with pytest.raises(ValueError, match="'x' has a part"):
        node(Part("pin"), name="x", children=[node()])


def test_changes_are_made_in_one_place() -> None:
    old = car()
    new = old.with_changes("front/left", color="red", name="l")
    assert new["front/l"].color == (1, 0, 0, 1)
    assert "front/left" in old and "front/left" not in new
    assert new["rear"] is old["rear"]
    front = new["front"]
    assert front.source is not None and front.source.name == "axle"
    assert front.source.children is front.children
    # Moving it leaves it the same axle.
    moved = old.with_changes("front", location=Location.translation(1, 0, 0))
    assert moved["front"].source is old["front"].source
    assert old.with_changes("", name="van").name == "van"
    assert old.with_changes("front", product=None)["front"].product is None
    pin = node(Part("pin"), name="pin", color="blue")
    swapped = old.with_changes("front/left", part=pin)["front/left"]
    assert (swapped.name, swapped.color, swapped.part) == (
        "left",
        (0, 0, 1, 1),
        pin.part,
    )
    with pytest.raises(ValueError, match="'right'"):
        old.with_changes("front/left", name="right")
    with pytest.raises(TypeError, match="colour"):
        old.with_changes("front", colour="red")  # type: ignore[call-arg]
    with pytest.raises(KeyError):
        old.with_changes("back", color="red")


def test_adding_and_removing() -> None:
    old = car()
    new = old.with_added("front", node(Part("brake"), name="brake")).without("rear")
    assert [p.path for p in new.walk()] == [
        ("front", "left"),
        ("front", "right"),
        ("front", "brake"),
    ]
    assert "roof" in old.with_added("", node(name="roof"))
    with pytest.raises(ValueError, match="'left'"):
        old.with_added("front", node(name="left"))
    with pytest.raises(ValueError, match="has a part"):
        old.with_added("front/left", node())
    with pytest.raises(KeyError):
        old.without("back")
    with pytest.raises(ValueError, match="top"):
        old.without("")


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
    placed = list(car.walk())
    assert [p.path for p in placed] == [
        ("front", "left"),
        ("front", "right"),
        ("rear", "left"),
        ("rear", "right"),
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
