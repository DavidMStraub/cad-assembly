"""STEP files from CadQuery and build123d, imported and exported again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_step_occt import names, solids

from cad_assembly import Location, Node, export_step, import_step, node, to_step

move = Location.translation


def cadquery_part(path: Path) -> None:
    cq = pytest.importorskip("cadquery")
    cq.exporters.export(cq.Workplane().box(1, 2, 3), str(path))


def cadquery_assembly(path: Path) -> None:
    cq = pytest.importorskip("cadquery")
    box = cq.Workplane().box(1, 2, 3)
    made = cq.Assembly(name="both").add(box, name="x", color=cq.Color(1, 0, 0))
    made.add(box, name="y", loc=cq.Location((5, 0, 0))).export(str(path))


def build123d_part(path: Path) -> None:
    bd = pytest.importorskip("build123d")
    bd.export_step(bd.Box(1, 2, 3), str(path))


def build123d_assembly(path: Path) -> None:
    bd = pytest.importorskip("build123d")
    x, y = bd.Box(1, 2, 3), bd.Pos(5, 0, 0) * bd.Box(1, 2, 3)
    x.label, y.label, x.color = "x", "y", bd.Color("red")
    bd.export_step(bd.Compound(label="both", children=[x, y]), str(path))


def place_twice(write: Any, tmp_path: Path, color: str | None = None) -> Path:
    write(tmp_path / "in.step")
    part = import_step(tmp_path / "in.step")
    placed = [node(part, name="a"), node(part, name="b", location=move(0, 0, 9))]
    out = tmp_path / "out.step"
    export_step(node(name="top", color=color, children=placed), out)
    return out


@pytest.mark.parametrize("write", [cadquery_part, build123d_part])
def test_parts(tmp_path: Path, write: Any) -> None:
    out = place_twice(write, tmp_path, "blue")
    assert names(out) == [("a",), ("b",)]
    first, second = solids(out)
    assert first[0] == pytest.approx([0, 0, 0], abs=1e-6)
    assert second[0] == pytest.approx([0, 0, 9], abs=1e-6)
    assert first[1] == pytest.approx(6)
    assert first[2] == second[2] == pytest.approx([0, 0, 1, 1], abs=1e-3)


@pytest.mark.parametrize("write", [cadquery_assembly, build123d_assembly])
def test_assemblies_keep_their_structure_and_colours(
    tmp_path: Path, write: Any
) -> None:
    out = place_twice(write, tmp_path)
    assert names(out) == [("a", "x"), ("a", "y"), ("b", "x"), ("b", "y")]
    found = solids(out)
    centers = [x for center, _, _ in found for x in center]
    assert centers == pytest.approx([0, 0, 0, 5, 0, 0, 0, 0, 9, 5, 0, 9], abs=1e-6)
    red = pytest.approx([1, 0, 0, 1], abs=1e-3)
    assert [color for _, _, color in found] == [red, None, red, None]


@pytest.mark.parametrize("write", [cadquery_assembly, build123d_assembly])
def test_assemblies_become_trees(tmp_path: Path, write: Any) -> None:
    write(tmp_path / "in.step")
    read = import_step(tmp_path / "in.step")
    assert read.name == "both"
    assert [child.name for child in read.children] == ["x", "y"]
    assert (read / "x").color == pytest.approx((1, 0, 0, 1), abs=1e-6)
    assert (read / "y").color is None
    assert (read / "y").location.isclose(move(5, 0, 0))
    # A part without a colour gets one from above; the other keeps its own.
    found = solids(place_twice(write, tmp_path, "blue"))
    red = pytest.approx([1, 0, 0, 1], abs=1e-3)
    blue = pytest.approx([0, 0, 1, 1], abs=1e-3)
    assert [color for _, _, color in found] == [red, blue, red, blue]


def test_our_own_files(tmp_path: Path) -> None:
    def write(path: Path) -> None:
        cadquery_part(path)
        part: Node = import_step(path)
        path.write_bytes(to_step(node(name="unit", children=[node(part, name="x")])))

    assert names(place_twice(write, tmp_path)) == [("a", "x"), ("b", "x")]


def test_solidfunc_reads_an_imported_part(tmp_path: Path) -> None:
    sf = pytest.importorskip("solidfunc")
    build123d_part(tmp_path / "in.step")
    part = import_step(tmp_path / "in.step")
    assert sf.volume(sf.import_shape(part)) == pytest.approx(6)
