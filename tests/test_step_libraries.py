"""Exported files, opened with the importers of other CAD libraries."""

from __future__ import annotations

from pathlib import Path

import pytest

from cad_assembly import Location, Node, export_step, node

sf = pytest.importorskip("solidfunc")

move = Location.translation


def pair() -> Node:
    """One part, twice."""
    pin = sf.box(size_x=1, size_y=2, size_z=3)
    return node(
        name="pair",
        children=[
            node(pin, name="a", color="red"),
            node(pin, name="b", color="blue", location=move(5, 0, 0)),
        ],
    )


def nested() -> Node:
    """One subassembly, twice, and turned the second time."""
    turned = move(0, 0, 9) * Location.rotation((0, 0, 1), 90)
    return node(
        name="top",
        children=[
            node(pair(), name="first"),
            node(pair(), name="second", location=turned),
        ],
    )


@pytest.mark.parametrize("kernel", ["solidcore", "occt"])
def test_solidfunc(tmp_path: Path, kernel: str) -> None:
    # SolidCore has its own STEP reader; all the others here use OpenCASCADE.
    export_step(nested(), tmp_path / "nested.step")
    with sf.kernel(kernel):
        shape = sf.import_step(tmp_path / "nested.step")
        assert sf.volume(shape) == pytest.approx(24)
        bounds = sf.bounds(shape)
    assert bounds.min == pytest.approx((-1, -1, 0), abs=1e-4)
    assert bounds.max == pytest.approx((5.5, 5.5, 12), abs=1e-4)


def test_build123d(tmp_path: Path) -> None:
    bd = pytest.importorskip("build123d")
    export_step(nested(), tmp_path / "nested.step")
    top = bd.import_step(tmp_path / "nested.step")
    assert top.label == "top"
    assert top.volume == pytest.approx(24)
    # It shows the names of the products, not of the nodes.
    assert [child.label for child in top.children] == ["pair", "pair"]
    leaves = [leaf for child in top.children for leaf in child.children]
    centers = [x for leaf in leaves for x in leaf.global_location.position]
    expected = [0, 0, 0, 5, 0, 0, 0, 0, 9, 0, 5, 9]
    assert centers == pytest.approx(expected, abs=1e-6)
    colors = [x for leaf in leaves for x in tuple(leaf.color)]
    assert colors == pytest.approx([1, 0, 0, 1, 0, 0, 1, 1] * 2, abs=1e-3)


def test_cadquery(tmp_path: Path) -> None:
    cq = pytest.importorskip("cadquery")
    export_step(pair(), tmp_path / "pair.step")
    read = cq.Assembly.importStep(str(tmp_path / "pair.step"))
    assert list(read.objects) == ["pair", "a", "b"]
    assert read.toCompound().Volume() == pytest.approx(12)
    placed = {name: (loc.toTuple()[0], color) for _, name, loc, color in read}
    assert placed["pair/a"][0] == pytest.approx((0, 0, 0), abs=1e-6)
    assert placed["pair/b"][0] == pytest.approx((5, 0, 0), abs=1e-6)
    assert placed["pair/a"][1].toTuple() == pytest.approx((1, 0, 0, 1), abs=1e-3)
    assert placed["pair/b"][1].toTuple() == pytest.approx((0, 0, 1, 1), abs=1e-3)


@pytest.mark.xfail(
    strict=True,
    raises=ValueError,
    reason="CadQuery 2.8 can't import a subassembly that is used twice",
)
def test_cadquery_with_a_repeated_subassembly(tmp_path: Path) -> None:
    cq = pytest.importorskip("cadquery")
    export_step(nested(), tmp_path / "nested.step")
    cq.Assembly.importStep(str(tmp_path / "nested.step"))
