from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from conftest import ForeignAssembly, Part

from cad_assembly import Location, Node, OpaqueShape, Product, from_cad_interface, node


def car() -> tuple[Node, Part, Part]:
    wheel, body = Part("wheel"), Part("body")
    axle = node(
        name="axle",
        children=[
            node(wheel, name="left", location=Location.translation(0, -50, 0)),
            node(wheel, name="right", location=Location.translation(0, 50, 0)),
        ],
    )
    tree = node(
        name="car",
        color="#336699",
        location=Location.rotation((0, 0, 1), 30),
        children=[
            node(body, name="body"),
            node(axle, name="front", location=Location.translation(100, 0, 0)),
            node(axle, name="rear", color="black"),
        ],
    )
    return tree, wheel, body


def test_each_part_gives_its_shape_once() -> None:
    tree, wheel, body = car()
    data = tree.__cad_interface__(accept=["brep_binary", "step"])
    assert [s["data"] for s in data["shapes"]] == [
        b"brep_binary:body",
        b"brep_binary:wheel",
    ]
    assert wheel.calls == body.calls == [["brep_binary", "step"]]


def test_the_dict_follows_the_spec() -> None:
    tree, _, _ = car()
    data = tree.__cad_interface__()
    assert (data["version"], data["type"]) == (1, "assembly")
    root = data["root"]
    assert root["name"] == "car" and root["shape"] is None
    assert root["location"] == Location.rotation((0, 0, 1), 30).matrix()
    body, front, _ = root["children"]
    assert body["shape"] == 0 and body["children"] == []
    assert [c["name"] for c in front["children"]] == ["left", "right"]
    assert [c["shape"] for c in front["children"]] == [1, 1]
    # The protocol has no other place for what "front" is.
    assert front["cad_assembly:product"] == {"name": "axle"}


def test_round_trip_keeps_everything() -> None:
    tree, _, _ = car()
    first = tree.__cad_interface__(accept=["step"])
    again = from_cad_interface(tree, accept=["step"]).__cad_interface__(accept=["step"])
    assert again == first


def test_round_trip_keeps_product_data() -> None:
    data = Product(name="Pin", number="7", properties={"mass": 1.5, "buy": True})
    tree = node(product=data, children=[node(Part("pin"), name="x")])
    read = from_cad_interface(tree)
    assert read.product == data
    assert read.children[0].product is None
    assert "cad_assembly:product" not in tree.__cad_interface__()["root"]["children"][0]


def test_round_trip_through_a_foreign_producer() -> None:
    data = ForeignAssembly().__cad_interface__()
    read = from_cad_interface(data)
    assert read.__cad_interface__() == data
    # Duplicate names survive reading, as the protocol allows.
    assert [c.name for c in read.children] == ["bolt", "bolt"]
    # Shared geometry stays shared.
    a, b = (c.part for c in read.children)
    assert isinstance(a, OpaqueShape) and a is b


def test_nodes_that_were_read_can_be_changed() -> None:
    read = from_cad_interface(ForeignAssembly())
    moved = dataclasses.replace(read, location=Location.translation(1, 0, 0))
    assert moved.children == read.children
    with pytest.raises(ValueError, match="'bolt'"):
        dataclasses.replace(read, children=(*read.children, node(name="nut")))


def test_a_shape_beside_children_becomes_a_child() -> None:
    data = ForeignAssembly().__cad_interface__()
    data["root"]["shape"] = 0
    read = from_cad_interface(data)
    assert read.part is None
    assert [child.name for child in read.children] == ["bolts", "bolt", "bolt"]
    assert len({id(p.part) for p in read.walk()}) == 1


def test_foreign_assemblies_become_subtrees() -> None:
    tree = node(name="kit", children=[node(ForeignAssembly(), name="fasteners")])
    placed = list(from_cad_interface(tree).walk())
    assert [p.path for p in placed] == [
        ("fasteners", 0),
        ("fasteners", 1),
    ]
    assert [p.location.origin for p in placed] == [(0, 0, 0), (5, 0, 0)]
    assert [p.color for p in placed] == [(1, 0, 0, 1), None]


def test_shapes_pass_through_unchanged() -> None:
    data = Part("pin").__cad_interface__(accept=["step"])
    read = from_cad_interface(data)
    assert isinstance(read.part, OpaqueShape)
    assert read.part.__cad_interface__(accept=["brep_text", "step"]) is data
    with pytest.raises(ValueError, match="only available as 'step'"):
        read.part.__cad_interface__(accept=["brep_text"])


def test_a_part_without_an_accepted_format_fails() -> None:
    tree = node(Part("pin", formats=["step"]))
    with pytest.raises(ValueError):
        tree.__cad_interface__(accept=["ocp"])


def test_accept_must_not_be_a_string() -> None:
    tree, _, _ = car()
    with pytest.raises(TypeError, match=r"\['step'\]"):
        tree.__cad_interface__(accept="step")
    with pytest.raises(TypeError):
        from_cad_interface(tree, accept="step")


@pytest.mark.parametrize(
    "data, error",
    [
        ({"version": 2, "type": "shape", "format": "step", "data": b""}, ValueError),
        ({"version": 1, "type": "mesh"}, ValueError),
        (
            {
                "version": 1,
                "type": "assembly",
                "shapes": [],
                "root": {
                    "name": None,
                    "location": Location().matrix(),
                    "color": None,
                    "shape": 0,
                    "children": [],
                },
            },
            ValueError,
        ),
    ],
)
def test_reading_rejects_bad_dicts(
    data: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        from_cad_interface(data)


def test_reading_rejects_non_producers() -> None:
    with pytest.raises(TypeError):
        from_cad_interface(object())
