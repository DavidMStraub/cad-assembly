"""Assemblies that are exported and imported again."""

from __future__ import annotations

import re
import warnings
from pathlib import Path
from typing import Any

import pytest
from test_step_occt import car, move, names, solids

from cad_assembly import (
    Location,
    Node,
    Product,
    export_step,
    from_step,
    import_step,
    node,
    to_step,
)
from cad_assembly._part21 import arguments, keyword, read_entities, reference

sf = pytest.importorskip("solidfunc")


@pytest.fixture(autouse=True)
def no_warnings() -> Any:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def again(tree: Node, tmp_path: Path) -> Node:
    export_step(tree, tmp_path / "again.step")
    return import_step(tmp_path / "again.step")


def same(a: Node, b: Node) -> None:
    """The same parts in the same places and colours."""
    left, right = list(a.walk()), list(b.walk())
    assert len(left) == len(right)
    for p, q in zip(left, right, strict=True):
        assert p.location.isclose(q.location, 1e-9)
        assert p.color == pytest.approx(q.color, abs=1e-9)
        assert sf.volume(sf.import_shape(node(p.part))) == pytest.approx(
            sf.volume(sf.import_shape(node(q.part)))
        )


def box(x: float = 1, y: float = 2, z: float = 3) -> Any:
    return sf.box(size_x=x, size_y=y, size_z=z)


def test_a_tree_comes_back(tmp_path: Path) -> None:
    tree = car()
    # The root's own place goes into those of its children.
    read = again(tree, tmp_path)
    same(read, tree)
    first = names(tmp_path / "again.step")
    colors = solids(tmp_path / "again.step")
    same(again(read, tmp_path), tree)
    assert names(tmp_path / "again.step") == first
    for one, two in zip(solids(tmp_path / "again.step"), colors, strict=True):
        assert one[0] == pytest.approx(two[0], abs=1e-6)
        assert one[1] == pytest.approx(two[1])
        assert one[2] == pytest.approx(two[2])


def test_shared_parts_stay_shared(tmp_path: Path) -> None:
    wheel = box()
    axle = node(
        name="axle",
        children=[node(wheel, name="l"), node(wheel, name="r", location=move(0, 9, 0))],
    )
    tree = node(
        name="car",
        color="blue",
        children=[
            node(axle, name="front"),
            node(axle, name="rear", location=move(20, 0, 0), color="red"),
        ],
    )
    read = again(tree, tmp_path)
    same(read, tree)
    # Each axle has a colour, not the wheels that both of them share.
    assert read["front"].source is read["rear"].source
    assert read["rear"].color == (1, 0, 0, 1)
    assert read["rear/l"].color is None
    assert len({id(p.part) for p in read.walk()}) == 1
    assert to_step(read).count(b"=PRODUCT(") == 3
    # So the shared axle can now be given other colours.
    read = read.with_changes("front", color=(0, 1, 0, 1))
    assert [p.color for p in read.walk()] == [(0, 1, 0, 1)] * 2 + [(1, 0, 0, 1)] * 2


def test_colours_from_three_levels_up(tmp_path: Path) -> None:
    a = node(name="a", children=[node(box(), name="pin")])
    b = node(name="b", children=[node(a, name="a1"), node(a, name="a2")])
    colored = [node(b, name=f"b{i}", color=c) for i, c in enumerate(["red", "blue"])]
    plain = node(b, name="b9")
    for children in (colored, [*colored, plain]):
        tree = node(name="c", children=children)
        same(again(tree, tmp_path), tree)


def test_product_data(tmp_path: Path) -> None:
    data = Product(
        number="M8",
        revision="B",
        description="it's ä",
        properties={"steel": "A2", "count": 3, "mass": 0.5, "buy": True},
    )
    pin = node(box(), name="pin", product=data)
    unit = Product(number="U-1", properties={"made": False})
    tree = node(
        name="unit",
        product=unit,
        children=[node(pin, name="a"), node(pin, name="b"), node(box(2), name="pin")],
    )
    read = again(tree, tmp_path)
    assert read.product == unit
    a = read["a"]
    assert a.source is not None and a.source.name == "pin" and a.product == data
    # A number that was only made up to be unique isn't a part number.
    assert read["pin"].product is None
    # The same file, read twice, has the same products.
    twice = node(name="top", children=[node(read, name="1"), node(read, name="2")])
    other = import_step(tmp_path / "again.step")
    both = node(name="top", children=[node(read, name="1"), node(other, name="2")])
    assert to_step(both) == to_step(twice)


def test_repeated_and_missing_names(tmp_path: Path) -> None:
    part = box()
    tree = node(name="top", children=[node(part), node(part, location=move(5, 0, 0))])
    read = again(tree, tmp_path)
    assert [child.name for child in read.children] == ["Part", "Part"]
    same(read, tree)


def test_an_empty_node_stays_empty(tmp_path: Path) -> None:
    tree = node(name="top", children=[node(name="empty"), node(box(), name="a")])
    read = again(tree, tmp_path)
    assert read["empty"].part is None
    same(read, tree)


def test_part_files_are_small_and_complete(tmp_path: Path) -> None:
    tree = node(name="top", children=[node(box(), name="a"), node(box(9), name="b")])
    read = again(tree, tmp_path)
    whole = (tmp_path / "again.step").read_bytes()
    for name, volume in (("a", 6), ("b", 54)):
        data = read[name].part.__cad_interface__(accept=["step"])["data"]
        assert data.count(b"=PRODUCT(") == 1
        assert b"NEXT_ASSEMBLY" not in data
        assert len(data) < 0.6 * len(whole)
        assert sf.volume(sf.import_shape(read[name])) == pytest.approx(volume)


def test_units(tmp_path: Path) -> None:
    export_step(car(), tmp_path / "mm.step")
    text = (tmp_path / "mm.step").read_bytes()
    millimetre = b"(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))"
    assert millimetre in text
    inch = (
        b"(CONVERSION_BASED_UNIT('INCH',#900001)LENGTH_UNIT()NAMED_UNIT(#900003));\n"
        b"#900001=LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#900002);\n"
        b"#900002=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));\n"
        b"#900003=DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.)"
    )
    # Only the assembly's own unit, which comes first in our files.
    (tmp_path / "inch.step").write_bytes(text.replace(millimetre, inch, 1))
    a = [p.location.origin for p in import_step(tmp_path / "mm.step").walk()]
    b = [p.location.origin for p in import_step(tmp_path / "inch.step").walk()]
    # Places within the assembly become 25.4 times as far.
    assert b == [pytest.approx([25.4 * x for x in origin]) for origin in a]


def write_with_opencascade(path: Path, levels: int, red: list[list[int]]) -> None:
    """A blue part, used twice on each level, and red on some routes to it.

    A route has 0 or 1 for each level, from the top.
    """
    from nanocct import (
        BRepPrimAPI,
        NCollection,
        Quantity,
        STEPCAFControl,
        STEPControl,
        TCollection,
        TDocStd,
        TopLoc,
        XCAFDoc,
        gp,
    )

    text = TCollection.TCollection_ExtendedString
    document = TDocStd.TDocStd_Document(text("x"))
    shapes = XCAFDoc.XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    colors = XCAFDoc.XCAFDoc_DocumentTool.ColorTool_s(document.Main())
    surface = XCAFDoc.XCAFDoc_ColorType.XCAFDoc_ColorSurf
    srgb = Quantity.Quantity_TypeOfColor.Quantity_TOC_sRGB

    def at(x: float) -> Any:
        moved = gp.gp_Trsf()
        moved.SetTranslation(gp.gp_Vec(x, 0, 0))
        return TopLoc.TopLoc_Location(moved)

    part = shapes.AddShape(BRepPrimAPI.BRepPrimAPI_MakeBox(1, 2, 3).Shape(), False)
    colors.SetColor(part, Quantity.Quantity_Color(0, 0, 1, srgb), surface)
    uses: list[list[Any]] = []
    for level in range(levels):
        above = shapes.NewShape()
        uses.insert(
            0, [shapes.AddComponent(above, part, at(i * 10 * 4**level)) for i in (0, 1)]
        )
        part = above
    shapes.UpdateAssemblies()
    for route in red:
        labels = NCollection.NCollection_Sequence__TDF_Label()
        for level, i in enumerate(route):
            labels.Append(uses[level][i])
        ok, found = shapes.SetSHUO(labels)
        assert ok
        red_ = Quantity.Quantity_Color(1, 0, 0, srgb)
        colors.SetColor(found.Label(), red_, surface)
    writer = STEPCAFControl.STEPCAFControl_Writer()
    writer.SetSHUOMode(True)
    writer.SetColorMode(True)
    writer.Transfer(document, STEPControl.STEPControl_StepModelType.STEPControl_AsIs)
    writer.Write(str(path))


@pytest.mark.parametrize("levels", [2, 3])
def test_colours_of_occurrences_written_by_opencascade(
    tmp_path: Path, levels: int
) -> None:
    write_with_opencascade(tmp_path / "occt.step", levels, [[1] * levels])
    placed = list(import_step(tmp_path / "occt.step").walk())
    assert len(placed) == 2**levels
    farthest = max(placed, key=lambda p: p.location.origin[0])
    assert farthest.location.origin[0] == sum(10 * 4**i for i in range(levels))
    assert farthest.color == (1, 0, 0, 1)
    assert [p.color for p in placed].count((0, 0, 1, 1)) == 2**levels - 1


def test_colours_that_differ_inside_a_shared_assembly(tmp_path: Path) -> None:
    # Of two parts in a shared assembly, one is red in one place, the other in
    # the other place.
    write_with_opencascade(tmp_path / "occt.step", 2, [[0, 0], [1, 1]])
    read = import_step(tmp_path / "occt.step")
    red, blue = (1, 0, 0, 1), (0, 0, 1, 1)
    assert [p.color for p in read.walk()] == [red, blue, blue, red]
    # Colours belong to a place, so it is still one assembly.
    assert to_step(read).count(b"=PRODUCT(") == 3
    same(again(read, tmp_path), read)


def test_a_structure_that_cannot_be_read_is_one_part(tmp_path: Path) -> None:
    tree = node(name="top", children=[node(box(), name="a"), node(box(4), name="b")])
    text = to_step(tree).replace(b"ITEM_DEFINED_TRANSFORMATION", b"SOMETHING_ELSE")
    (tmp_path / "odd.step").write_bytes(text)
    with pytest.warns(UserWarning, match="odd.step is imported as one part"):
        read = import_step(tmp_path / "odd.step")
    assert read.children == ()
    assert read.part.__cad_interface__(accept=["step"])["data"] == text


def test_an_assembly_with_geometry_of_its_own(tmp_path: Path) -> None:
    # Fusion writes these. Here, c becomes geometry of the subassembly.
    data = Product(number="S-1", revision="B", properties={"mass": 3})
    parts = [
        node(box(), name="a", color="red"),
        node(box(4), name="b", location=move(9, 0, 0)),
        node(box(7), name="c", color="blue"),
    ]
    sub = node(name="sub", product=data, children=parts)
    places = [node(sub, name="one"), node(sub, name="two", location=move(0, 9, 0))]
    tree = node(name="top", children=places)
    entities = read_entities(to_step(tree))

    def of_kind(kind: str) -> list[tuple[int, list[str]]]:
        return [(n, arguments(e)) for n, e in entities.items() if keyword(e) == kind]

    usage, fields = next(
        x for x in of_kind("NEXT_ASSEMBLY_USAGE_OCCURRENCE") if x[1][1] == "'c'"
    )
    whole, part = reference(fields[3]), reference(fields[4])
    representation = {}
    for number, (shape, holder) in of_kind("SHAPE_DEFINITION_REPRESENTATION"):
        definition = reference(arguments(entities[reference(shape)])[2])
        representation[definition] = holder
        if definition == part:
            del entities[number]
    for number, (_, shape) in of_kind("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"):
        if reference(arguments(entities[reference(shape)])[2]) == usage:
            del entities[number], entities[reference(shape)]
    del entities[usage]
    entities[max(entities) + 1] = (
        "SHAPE_REPRESENTATION_RELATIONSHIP('','',"
        f"{representation[whole]},{representation[part]})"
    )
    header = to_step(tree).split(b"DATA;")[0].decode()
    body = "".join(f"#{n}={e};\n" for n, e in entities.items())
    (tmp_path / "own.step").write_text(
        f"{header}DATA;\n{body}ENDSEC;\nEND-ISO-10303-21;\n"
    )

    def by_volume(tree: Node) -> list[Any]:
        return sorted(
            (
                round(sf.volume(sf.import_shape(node(p.part))), 6),
                tuple(round(x, 6) for x in p.location.origin),
                p.color,
            )
            for p in tree.walk()
        )

    read = import_step(tmp_path / "own.step")
    assert by_volume(read) == by_volume(tree)
    one = read["one"]
    assert [child.name for child in one.children] == ["sub", "a", "b"]
    assert one.product == data
    assert one.children[0].product is None
    back = again(read, tmp_path)
    assert by_volume(back) == by_volume(tree)
    assert back["one"].product == data
    assert to_step(read).count(b"'S-1'") == 1


def test_placements_with_swapped_axes(tmp_path: Path) -> None:
    # HOOPS Exchange names the axes of the assembly first.
    tree = car()
    text, count = re.subn(
        rb"(ITEM_DEFINED_TRANSFORMATION\([^#]*)(#\d+),(#\d+)",
        rb"\1\3,\2",
        to_step(tree),
    )
    assert count
    (tmp_path / "swapped.step").write_bytes(text)
    same(import_step(tmp_path / "swapped.step"), tree)


def test_a_single_part_keeps_its_file(tmp_path: Path) -> None:
    export_step(node(box(), name="pin", color="red"), tmp_path / "pin.step")
    read = import_step(tmp_path / "pin.step")
    assert (read.name, read.color, read.children) == ("pin", (1, 0, 0, 1), ())
    data = read.part.__cad_interface__(accept=["step"])["data"]
    assert data == (tmp_path / "pin.step").read_bytes()


def test_colours_of_faces_stay_with_the_part(tmp_path: Path) -> None:
    data = to_step(node(box(), name="pin")).decode()
    face = data.split("=ADVANCED_FACE(")[0].rsplit("#", 1)[1]
    extra = (
        "#900001=COLOUR_RGB('',1.,0.,0.);\n"
        "#900002=FILL_AREA_STYLE_COLOUR('',#900001);\n"
        "#900003=FILL_AREA_STYLE('',(#900002));\n"
        "#900004=SURFACE_STYLE_FILL_AREA(#900003);\n"
        "#900005=SURFACE_SIDE_STYLE('',(#900004));\n"
        "#900006=SURFACE_STYLE_USAGE(.BOTH.,#900005);\n"
        "#900007=PRESENTATION_STYLE_ASSIGNMENT((#900006));\n"
        f"#900008=STYLED_ITEM('',(#900007),#{face});\n"
        "#900009=MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION("
        "'',(#900008),#9);\nENDSEC;\nEND-ISO"
    )
    path = tmp_path / "pin.step"
    path.write_text(data.replace("ENDSEC;\nEND-ISO", extra))
    pin = import_step(path)
    assert pin.color is None
    tree = node(name="top", children=[node(pin, name="a"), node(box(5), name="b")])
    read = again(tree, tmp_path)
    kept = read["a"].part.__cad_interface__(accept=["step"])["data"]
    other = read["b"].part.__cad_interface__(accept=["step"])["data"]
    assert kept.count(b"=STYLED_ITEM(") == 1
    assert kept.count(b"=MECHANICAL_DESIGN") == 1
    assert b"STYLED_ITEM" not in other


def test_step_data_without_a_file() -> None:
    data = to_step(car())
    assert to_step(from_step(data)) == to_step(from_step(data))
    same(from_step(data), car())
    with pytest.raises(ValueError, match="can't import the STEP data"):
        from_step(b"solid")
    with pytest.raises(TypeError, match="bytes"):
        from_step("car.step")  # type: ignore[arg-type]


def test_changing_an_imported_assembly(tmp_path: Path) -> None:
    axle = node(
        name="axle",
        children=[node(box(), name="l"), node(box(), name="r", location=move(0, 9, 0))],
    )
    tree = node(
        name="car", children=[node(axle, name="front"), node(axle, name="rear")]
    )
    read = again(tree, tmp_path)
    changed = (
        read.with_changes("front/l", color="red")
        .with_changes("rear", location=move(50, 0, 0))
        .without("rear/r")
        .with_added("front", node(box(7), name="brake"))
    )
    result = again(changed, tmp_path)
    same(result, changed)
    assert [p.path for p in result.walk()] == [
        ("front", "l"),
        ("front", "r"),
        ("front", "brake"),
        ("rear", "l"),
    ]
    assert result["front/l"].color == (1, 0, 0, 1)
    same(read, tree)  # which didn't change


def test_a_part_number_belongs_to_one_assembly(tmp_path: Path) -> None:
    axle = node(
        name="axle",
        product=Product(number="A-100"),
        children=[node(box(), name="l"), node(box(), name="r", location=move(0, 9, 0))],
    )
    tree = node(
        name="car", children=[node(axle, name="front"), node(axle, name="rear")]
    )
    # Colours belong to a place, so this is still the same axle.
    painted = tree.with_changes("front/l", color="red")
    same(again(painted, tmp_path), painted)
    assert to_step(painted).count(b"'A-100'") == 1
    shorter = tree.without("front/r")
    with pytest.raises(ValueError, match="two different products.*'A-100'"):
        to_step(shorter)
    to_step(shorter.with_changes("front", product=Product(number="A-101")))


def test_moving_an_imported_assembly(tmp_path: Path) -> None:
    turn = Location.rotation((1, 1, 0), 50)
    read = again(car(), tmp_path)
    moved = node(name="top", children=[node(read, name="a", location=turn)])
    export_step(moved, tmp_path / "moved.step")
    found = sorted(c for c, _, _ in solids(tmp_path / "moved.step"))
    expected = sorted(
        list(p.location.apply(sf.centroid(sf.import_shape(node(p.part)))))
        for p in moved.walk()
    )
    assert found == [pytest.approx(c, abs=1e-4) for c in expected]
