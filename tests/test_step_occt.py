"""Exported files as OpenCASCADE reads them, with real parts from solidfunc."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from cad_assembly import (
    Color,
    Location,
    Node,
    Product,
    export_step,
    node,
    to_step,
)

sf = pytest.importorskip("solidfunc")
pytest.importorskip("nanocct")

move = Location.translation
Solid = tuple[list[float], float, list[float] | None]
"""The centre, volume and colour of a solid."""


class Raw:
    """A part that gives fixed STEP bytes."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def __cad_interface__(
        self, *, accept: Sequence[str] | None = None
    ) -> dict[str, Any]:
        return {"version": 1, "type": "shape", "format": "step", "data": self.data}


def read(path: Path) -> tuple[Any, Any]:
    from nanocct import NCollection, STEPCAFControl, TCollection, TDocStd, XCAFDoc

    document = TDocStd.TDocStd_Document(TCollection.TCollection_ExtendedString("x"))
    reader = STEPCAFControl.STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    reader.SetSHUOMode(True)
    reader.SetMetaMode(True)
    reader.SetProductMetaMode(True)
    assert reader.ReadFile(str(path)).name == "IFSelect_RetDone"
    assert reader.Transfer(document)
    roots = NCollection.NCollection_Sequence__TDF_Label()
    XCAFDoc.XCAFDoc_DocumentTool.ShapeTool_s(document.Main()).GetFreeShapes(roots)
    assert roots.Length() == 1
    return document, roots.Value(1)


def solids(path: Path) -> list[Solid]:
    """Every solid in the file, where it ends up and in the colour it has there."""
    from nanocct import (
        BRepCheck,
        BRepGProp,
        GProp,
        NCollection,
        Quantity,
        TopAbs,
        TopExp,
        TopLoc,
        XCAFDoc,
        XCAFPrs,
    )

    document, root = read(path)
    map_type = (
        "NCollection_IndexedDataMap__TopoDS_Shape__XCAFPrs_Style"
        "__TopTools_ShapeMapHasher"
    )
    styles = getattr(NCollection, map_type)()
    XCAFPrs.XCAFPrs.CollectStyleSettings_s(root, TopLoc.TopLoc_Location(), styles)
    shape = XCAFDoc.XCAFDoc_ShapeTool.GetShape_s(root)
    found: list[Solid] = []
    explorer = TopExp.TopExp_Explorer(shape, TopAbs.TopAbs_ShapeEnum.TopAbs_SOLID)
    while explorer.More():
        solid = explorer.Current()
        assert BRepCheck.BRepCheck_Analyzer(solid).IsValid()
        props = GProp.GProp_GProps()
        BRepGProp.BRepGProp.VolumeProperties_s(solid, props)
        center = props.CentreOfMass()
        shown = None
        if styles.Contains(solid) and styles.FindFromKey(solid).IsSetColorSurf():
            rgba = styles.FindFromKey(solid).GetColorSurfRGBA()
            rgb = rgba.GetRGB().Values(Quantity.Quantity_TypeOfColor.Quantity_TOC_sRGB)
            shown = [*rgb[-3:], rgba.Alpha()]
        found.append(([center.X(), center.Y(), center.Z()], props.Mass(), shown))
        explorer.Next()
    del document
    return found


def names(path: Path) -> list[tuple[str, ...]]:
    """The occurrence names from below the root down to each part."""
    from nanocct import TDF, NCollection, TDataStd, XCAFDoc

    tool = XCAFDoc.XCAFDoc_ShapeTool

    def name(label: Any) -> str:
        ok, found = label.FindAttribute(TDataStd.TDataStd_Name.GetID_s())
        return found.Get().ToExtString() if ok else ""

    def visit(label: Any, above: tuple[str, ...]) -> list[tuple[str, ...]]:
        parts = NCollection.NCollection_Sequence__TDF_Label()
        if not tool.GetComponents_s(label, parts):
            return [above]
        result = []
        for i in range(1, parts.Length() + 1):
            part = parts.Value(i)
            target = TDF.TDF_Label()
            assert tool.GetReferredShape_s(part, target)
            result += visit(target, (*above, name(part)))
        return result

    document, root = read(path)
    found = visit(root, ())
    del document
    return found


def check(tree: Node, path: Path) -> None:
    """The file has every part of ``tree.walk()``, in its place and colour."""
    export_step(tree, path)

    def key(solid: Solid) -> list[float]:
        return [round(x, 3) + 0.0 for x in (*solid[0], solid[1])]

    expected: list[Solid] = []
    for placed in tree.walk():
        center = list(placed.location.apply(sf.centroid(placed.part)))
        color: Color | None = placed.color
        shown = None if color is None else list(color)
        expected.append((center, sf.volume(placed.part), shown))
    found = solids(path)
    assert len(found) == len(expected)
    for a, b in zip(sorted(found, key=key), sorted(expected, key=key), strict=True):
        assert a[0] == pytest.approx(b[0], abs=1e-4)
        assert a[1] == pytest.approx(b[1], rel=1e-5)
        assert a[2] == (None if b[2] is None else pytest.approx(b[2], abs=1e-3))


def car() -> Node:
    wheel = sf.cylinder(diameter=10, height=4) - sf.box(size_x=2, size_y=3, size_z=9)
    axle = node(
        name="axle",
        children=[
            node(wheel, name="left", location=move(0, -50, 0)),
            node(
                wheel,
                name="right",
                location=Location.rotation((1, 0, 0), 70, center=(0, 50, 1)),
                color=(0, 1, 0, 0.5),
            ),
        ],
    )
    return node(
        name="Käfer 'x' 車",
        color="#336699",
        location=Location.rotation((1, 2, 3), 40) * move(1, 2, 3),
        children=[
            node(sf.box(size_x=100, size_y=20, size_z=5), name="body"),
            node(axle, name="front", location=move(100, 0, 0)),
            node(axle, name="rear", color="red"),
        ],
    )


def test_places_and_colours(tmp_path: Path) -> None:
    check(car(), tmp_path / "car.step")


def test_names(tmp_path: Path) -> None:
    export_step(car(), tmp_path / "car.step")
    assert names(tmp_path / "car.step") == [
        ("body",),
        ("front", "left"),
        ("front", "right"),
        ("rear", "left"),
        ("rear", "right"),
    ]


def test_product_data(tmp_path: Path) -> None:
    from nanocct import TDataStd

    data = Product(
        number="B-7",
        description="a block",
        properties={"material": "steel", "count": 3, "mass": 1.5},
    )
    cube = sf.box(size_x=1, size_y=1, size_z=1)
    part = node(cube, name="block", product=data)
    for tree in (part, node(name="block", children=[node(cube)], product=data)):
        export_step(tree, tmp_path / "block.step")
        document, root = read(tmp_path / "block.step")
        ok, found = root.FindAttribute(TDataStd.TDataStd_NamedData.GetID_s())
        assert ok
        texts = found.GetStringsContainer().items()
        assert {k.ToExtString(): v.ToExtString() for k, v in texts} == {
            "ProductID": "B-7",
            "ProductName": "block",
            "Description": "a block",
            "material": "steel",
        }
        integers = found.GetIntegersContainer().items()
        assert {k.ToExtString(): v for k, v in integers} == {"count": 3}
        reals = found.GetRealsContainer().items()
        assert {k.ToExtString(): v for k, v in reals} == {"mass": 1.5}
        del document


def test_colours_of_a_part_shared_by_subassemblies(tmp_path: Path) -> None:
    pin = node(sf.box(size_x=1, size_y=2, size_z=3), name="pin")
    a = node(name="a", children=[pin, node(pin, name="other", location=move(5, 0, 0))])
    colored = [
        node(a, name=f"a{i}", location=move(0, 5 * i, 0), color=c)
        for i, c in enumerate(["red", "blue", "red", "orange"])
    ]

    def twice(children: list[Node]) -> Node:
        b = node(name="b", children=children)
        up = node(b, name="up", location=move(0, 0, 9))
        return node(name="c", children=[node(b, name="down"), up])

    check(twice(colored), tmp_path / "all.step")
    # The same with a part that has no colour in some places.
    plain = node(a, name="plain", location=move(0, -5, 0))
    check(twice([*colored, plain]), tmp_path / "some.step")


@pytest.mark.parametrize("color", [None, "red"])
@pytest.mark.parametrize("location", [Location(), move(1, 2, 3)])
def test_a_single_part(tmp_path: Path, color: str | None, location: Location) -> None:
    part = sf.box(size_x=1, size_y=2, size_z=3)
    check(node(part, color=color, location=location), tmp_path / "part.step")


def test_parts_in_other_units(tmp_path: Path) -> None:
    data = sf.box(size_x=1, size_y=2, size_z=3).__cad_interface__(accept=["step"])
    meters = data["data"].replace(b"SI_UNIT(.MILLI.,.METRE.)", b"SI_UNIT($,.METRE.)")
    assert meters != data["data"]
    tree = node(name="mixed", children=[node(Raw(meters), location=move(7, 0, 0))])
    export_step(tree, tmp_path / "mixed.step")
    ((center, volume, _),) = solids(tmp_path / "mixed.step")
    assert center == pytest.approx([7, 0, 1500])
    assert volume == pytest.approx(6e9)


def test_a_part_whose_file_is_an_assembly(tmp_path: Path) -> None:
    inner = car()
    outer = node(
        name="outer",
        children=[
            node(Raw(to_step(inner)), name="a", location=move(0, 0, 300)),
            node(sf.box(size_x=1, size_y=1, size_z=1), name="axle"),
        ],
    )
    export_step(outer, tmp_path / "outer.step")
    assert len(solids(tmp_path / "outer.step")) == 6
    assert names(tmp_path / "outer.step")[1] == ("a", "front", "left")


def test_parts_from_different_kernels(tmp_path: Path) -> None:
    children = []
    for i, name in enumerate(["solidcore", "occt"]):
        with sf.kernel(name):
            part = sf.box(size_x=4, size_y=5, size_z=6)
        children += [
            node(part, name=f"{name} a", color="red", location=move(0, 9 * i, 0)),
            node(part, name=f"{name} b", location=move(9, 9 * i, 0)),
        ]
    check(node(name="kernels", children=children), tmp_path / "kernels.step")
