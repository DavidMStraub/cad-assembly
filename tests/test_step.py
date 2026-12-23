"""The STEP file as text, with a minimal hand-written part."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from cad_assembly import (
    Location,
    Node,
    Product,
    export_step,
    from_cad_interface,
    import_step,
    node,
    to_step,
)
from cad_assembly._part21 import arguments, read_entities, real, string, unquote

PART = """\
ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('it''s; DATA;'),'2;1');
FILE_NAME('','',(''),(''),'','','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));
ENDSEC;
DATA;
/* a comment; with 'quotes */
#10 = APPLICATION_CONTEXT('x');
#20 = APPLICATION_PROTOCOL_DEFINITION('','automotive_design',2000,#10);
#30 = PRODUCT_CONTEXT('',#10,'mechanical');
#40 = PRODUCT({id},{name},'see #10; (''a'',b)',(#30));
#50 = PRODUCT_DEFINITION_FORMATION('','',#40);
#60 = PRODUCT_DEFINITION_CONTEXT('',#10,'design');
#70 = PRODUCT_DEFINITION('design','',#50,#60);
#80 = PRODUCT_DEFINITION_SHAPE('','',#70);
#90 = SHAPE_DEFINITION_REPRESENTATION(#80,#100);
#100 = ADVANCED_BREP_SHAPE_REPRESENTATION('',(#110),
  #120);
#110 = {solid};
#120 = REPRESENTATION_CONTEXT('','');
{extra}ENDSEC;
END-ISO-10303-21;
"""


class StepPart:
    def __init__(
        self,
        name: str = "'Part'",
        id: str = "''",
        solid: str = "MANIFOLD_SOLID_BREP('',$)",
        extra: str = "",
        text: str | None = None,
    ) -> None:
        made = PART.format(name=name, id=id, solid=solid, extra=extra)
        self.data = (made if text is None else text).encode("latin-1")
        self.calls = 0

    def __cad_interface__(
        self, *, accept: Sequence[str] | None = None
    ) -> dict[str, Any]:
        assert accept == ["step"]
        self.calls += 1
        return {"version": 1, "type": "shape", "format": "step", "data": self.data}


def find(tree: Node, kind: str) -> list[list[str]]:
    """The arguments of each entity of one type in the exported file."""
    entities = read_entities(to_step(tree)).values()
    return [arguments(e) for e in entities if e.startswith(f"{kind}(")]


def products(tree: Node) -> list[tuple[str, str]]:
    return [(a[0], a[1]) for a in find(tree, "PRODUCT")]


def occurrences(tree: Node) -> list[str]:
    return [a[1] for a in find(tree, "NEXT_ASSEMBLY_USAGE_OCCURRENCE")]


def test_shared_nodes_are_one_product() -> None:
    wheel = StepPart()
    axle = node(name="axle", children=[node(wheel, name="l"), node(wheel, name="r")])
    car = node(name="car", children=[node(axle, name="front"), node(axle, name="rear")])
    assert wheel.calls == 0
    assert products(car) == [
        ("'Part'", "'Part'"),
        ("'axle'", "'axle'"),
        ("'car'", "'car'"),
    ]
    assert wheel.calls == 1
    assert occurrences(car) == ["'l'", "'r'", "'front'", "'rear'"]
    # Copies of a subassembly are the same product too.
    copies = from_cad_interface(car, accept=["step"])
    assert occurrences(copies).count("'l'") == 1


def test_references_are_complete_and_there_is_one_application_context() -> None:
    parts = [StepPart(), StepPart("'other'")]
    tree = node(children=[node(parts[0], color="red"), node(parts[1])])
    text = to_step(tree).decode()
    entities = read_entities(text.encode())
    for entity in entities.values():
        bare = re.sub(r"'[^']*'", "", entity)
        assert all(int(n) in entities for n in re.findall(r"#(\d+)", bare))
    assert text.count("=APPLICATION_CONTEXT(") == 1
    assert text.count("=APPLICATION_PROTOCOL_DEFINITION(") == 1
    # Text that only looks like a reference stays.
    assert text.count("'see #10; (''a'',b)'") == 2


def test_the_file_is_repeatable(tmp_path: Path) -> None:
    tree = node(StepPart(), name="a", color="red")
    export_step(tree, tmp_path / "a.step")
    assert (tmp_path / "a.step").read_bytes() == to_step(tree)


def test_product_names_and_ids() -> None:
    # Different parts with one name are different products, but equal ones aren't.
    a = node(children=[node(StepPart(), name="pin", color=c) for c in ("red",)])
    other = StepPart(solid="MANIFOLD_SOLID_BREP('other',$)")
    b = node(children=[node(a, name="1"), node(other, name="pin")])
    assert products(b)[:2] == [("'pin'", "'pin'"), ("'Assembly'", "'Assembly'")]
    assert ("'pin-2'", "'pin'") in products(b)
    c = node(children=[node(a, name="1"), node(StepPart(), name="pin")])
    assert len(products(c)) == len(products(b)) - 1
    # The part's own name is used if its nodes disagree or have none.
    assert products(node(StepPart("'bolt'"))) == [("'bolt'", "'bolt'")]
    assert products(node(StepPart("''"))) == [("'Part'", "'Part'")]
    # A part number is kept.
    assert products(node(StepPart("'bolt'", "'M8-20'"), name="x")) == [
        ("'M8-20'", "'x'")
    ]


def revisions(tree: Node) -> list[str]:
    return [a[0] for a in find(tree, "PRODUCT_DEFINITION_FORMATION")]


def test_product_data() -> None:
    part = StepPart("'bolt'", "'X1'")
    data = Product(name="Screw", number="M8", revision="B", description="it's one")
    pair = node(
        name="pair",
        product=Product(number="P-1", revision="2"),
        # One node is enough to describe the part.
        children=[node(part, name="a", product=data), node(part, name="b")],
    )
    assert [a[:3] for a in find(pair, "PRODUCT")] == [
        ["'M8'", "'Screw'", "'it''s one'"],
        ["'P-1'", "'pair'", "''"],
    ]
    assert revisions(pair) == ["'B'", "'2'"]
    # What isn't given stays as in the part's file.
    kept = node(part, product=Product(revision="C"))
    assert products(kept) == [("'X1'", "'bolt'")]
    assert find(kept, "PRODUCT")[0][2] == "'see #10; (''a'',b)'"
    assert revisions(kept) == ["'C'"]


def test_a_subassembly_in_a_node_with_product_data_keeps_its_own() -> None:
    axle = node(StepPart(), name="axle", product=Product(number="A"))
    unit = node(axle, name="unit", product=Product(number="U"))
    assert [i for i, _ in products(node(name="top", children=[unit]))] == [
        "'A'",
        "'U'",
        "'top'",
    ]


def test_part_numbers_are_never_changed_or_shared() -> None:
    a, b = (node(StepPart(f"'{n}'"), name=n, product=Product(number="7")) for n in "ab")
    with pytest.raises(ValueError, match="two different products.*'7'"):
        to_step(node(children=[a, b]))
    # The same part read twice is the same product, though.
    again = node(StepPart("'a'"), name="a2", product=Product(number="7"))
    assert len(products(node(children=[a, again]))) == 2
    # An id made from a name avoids a number, whichever comes first.
    named = node(StepPart(), name="7")
    assert [i for i, _ in products(node(children=[named, a]))][:2] == ["'7-2'", "'7'"]
    part = StepPart()
    one, two = (node(part, name=n, product=Product(number=n)) for n in "12")
    with pytest.raises(ValueError, match="other product data"):
        to_step(node(children=[one, two]))


def test_properties() -> None:
    values: dict[str, str | bool | int | float]
    values = {"steel": "A2", "count": 3, "mass": 0.5, "buy": True, "make": False}
    tree = node(StepPart(), product=Product(properties=values))
    text = to_step(tree).decode()
    assert "DESCRIPTIVE_REPRESENTATION_ITEM('steel','A2')" in text
    assert "INTEGER_REPRESENTATION_ITEM('count',3.)" in text
    assert "REAL_REPRESENTATION_ITEM('mass',0.5)" in text
    assert "BOOLEAN_REPRESENTATION_ITEM('buy',.T.)" in text
    assert "BOOLEAN_REPRESENTATION_ITEM('make',.F.)" in text
    assert "Rec.Pracs." in text
    assert "Rec.Pracs." not in to_step(node(StepPart())).decode()


def test_properties_in_the_file_are_replaced_not_repeated(tmp_path: Path) -> None:
    path = tmp_path / "a.step"
    data = Product(
        revision="A", description="x", properties={"mass": 1.5, "steel": "A2"}
    )
    export_step(node(StepPart(), name="a", product=data), path)
    read = import_step(path)
    assert read.product == data
    text = to_step(read).decode()
    assert text.count("=GENERAL_PROPERTY(") == 2
    heavier = Product(properties={"mass": 2.5, "new": True})
    text = to_step(dataclasses.replace(read, product=heavier)).decode()
    assert text.count("=GENERAL_PROPERTY(") == 3
    assert "('mass',2.5)" in text and "('mass',1.5)" not in text


def test_strings_are_read_as_they_are_written() -> None:
    for text in ("it's ä\\\n", "🚗 車", "", "a\\X2\\b"):
        assert unquote(string(text)) == text
    assert unquote(r"'\X\E4\S\d\PA\'") == "ää"
    assert unquote("'\u00c3\u00a4'") == "ä"  # UTF-8, which isn't allowed


def test_a_moved_root_part_gets_an_assembly() -> None:
    part = StepPart()
    assert occurrences(node(part, name="a")) == []
    moved = node(part, name="a", location=Location.translation(1, 0, 0))
    assert occurrences(moved) == ["'a'"]


def test_a_solid_that_has_a_colour_is_not_styled_twice() -> None:
    part = StepPart(extra="#130 = STYLED_ITEM('own',(#140),#110);\n#140 = X();\n")
    plain, red = node(part), node(part, color="red")
    for tree, style in ((plain, "X()"), (red, "PRESENTATION_STYLE_ASSIGNMENT(")):
        (item,) = find(tree, "STYLED_ITEM")
        (used,) = arguments(item[1])
        assert read_entities(to_step(tree))[int(used[1:])].startswith(style)


def test_a_colour_from_far_above_names_the_whole_path() -> None:
    a = node(name="a", children=[node(StepPart(), name="pin")])
    b = node(name="b", children=[node(a, name="a1")])
    c = node(
        name="c",
        children=[node(b, name="b1", color="red"), node(b, name="b2", color="blue")],
    )
    entities = read_entities(to_step(c))
    usages = {
        i: arguments(e)
        for i, e in entities.items()
        if e.startswith(("NEXT_ASSEMBLY", "SPECIFIED_HIGHER"))
    }

    def path(usage: str) -> str:
        found = usages[int(usage[1:])]
        if len(found) == 6:
            return found[1]
        return path(found[6]) + path(found[7])

    # Red is the part's own colour, so only blue needs an override.
    (style,) = find(c, "OVER_RIDING_STYLED_ITEM")
    (by_context,) = arguments(style[1])
    where = arguments(entities[int(by_context[1:])])[1]
    (shape,) = (
        a[0] for a in find(c, "SHAPE_DEFINITION_REPRESENTATION") if a[1] == where
    )
    usage = arguments(entities[int(shape[1:])])[2]
    assert path(usage) == "'b2''a1''pin'"

    # The same in the newer form, whose path is a list from the top down.
    (newer,) = find(c, "CONTEXT_DEPENDENT_OVER_RIDING_STYLED_ITEM")
    assert newer[2:4] == style[2:4]
    placed = {
        a[0]: usages[int(arguments(entities[int(a[1][1:])])[2][1:])][1]
        for a in find(c, "CONTEXT_DEPENDENT_SHAPE_REPRESENTATION")
    }
    assert [placed[r] for r in arguments(newer[4])] == ["'b2'", "'a1'", "'pin'"]


def test_curves_get_a_curve_style() -> None:
    wire = node(StepPart(solid="GEOMETRIC_CURVE_SET('',($))"), color="red")
    assert len(find(wire, "CURVE_STYLE")) == 1
    assert find(wire, "SURFACE_STYLE_USAGE") == []


def test_literals() -> None:
    assert [real(x) for x in (1, -0.0, 1e-7, 1.5e300)] == [
        "1.0",
        "0.0",
        "1.E-7",
        "1.5E300",
    ]
    assert string("it's ä\\\n") == r"'it''s \X2\00E4\X0\\\\X2\000A\X0\'"
    assert string("🚗") == r"'\X4\0001F697\X0\'"
    assert arguments("A('x,)',(#1,B(2)),$)") == ["'x,)'", "(#1,B(2))", "$"]
    assert arguments("A()") == []


@pytest.mark.parametrize(
    "text, message",
    [
        ("DBRep_DrawableShape", "not a STEP file"),
        (PART[: PART.index("#100 =")], "cut off"),
        (PART.replace("SHAPE_DEFINITION_REPRESENTATION", "X"), "top-level product"),
        (PART.replace("#110 = {solid};\n", ""), "no entity #110"),
        (PART.replace("DATA;\n/*", "REFERENCE;\nENDSEC;\nDATA;\n/*"), "other files"),
    ],
)
def test_refuses_parts_it_cannot_read(text: str, message: str) -> None:
    text = text.replace("{name}", "''").replace("{id}", "''").replace("{extra}", "")
    text = text.replace("{solid}", "MANIFOLD_SOLID_BREP('',$)")
    with pytest.raises(ValueError, match=message):
        to_step(node(StepPart(text=text)))


def test_import_refuses_a_bad_file_at_once(tmp_path: Path) -> None:
    path = tmp_path / "bad.step"
    path.write_bytes(b"solid ascii stl")
    with pytest.raises(ValueError, match="bad.step: not a STEP file"):
        import_step(path)


def test_import_keeps_the_name_in_the_file(tmp_path: Path) -> None:
    path = tmp_path / "bolt.step"
    path.write_bytes(StepPart("'bolt'").data)
    part = import_step(path)
    assert products(node(name="top", children=[node(part, name="left")])) == [
        ("'bolt'", "'bolt'"),
        ("'top'", "'top'"),
    ]


def test_refuses_an_assembly_without_parts() -> None:
    with pytest.raises(ValueError, match="no parts"):
        to_step(node(name="empty"))
    with pytest.raises(TypeError, match="Node"):
        to_step(StepPart())  # type: ignore[arg-type]
