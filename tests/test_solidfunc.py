"""With real parts: solidfunc produces them and consumes the assembly."""

from __future__ import annotations

import pytest

from cad_assembly import Location, from_step, node, to_step

sf = pytest.importorskip("solidfunc")


def test_solidfunc_reads_an_assembly_of_its_own_parts() -> None:
    cube = sf.box(size_x=10, size_y=10, size_z=10)
    tree = node(
        name="pair",
        children=[
            node(cube, name="a"),
            node(cube, name="b", location=Location.translation(20, 0, 0)),
        ],
    )
    data = tree.__cad_interface__(accept=["step"])
    assert len(data["shapes"]) == 1
    both = sf.import_shape(tree)
    assert sf.volume(both) == pytest.approx(2000, rel=1e-9)
    assert sf.bounds(both).max == pytest.approx((25, 5, 10))


def test_parts_of_a_step_file_become_solidfunc_shapes() -> None:
    cube = sf.box(size_x=10, size_y=10, size_z=10)
    pair = node(
        name="pair",
        children=[
            node(cube, name="a", color="red"),
            node(cube, name="b", location=Location.translation(20, 0, 0)),
        ],
    )
    read = from_step(to_step(pair))
    live = read.map_parts(sf.import_shape)
    a, b = (p.part for p in live.walk())
    assert a is b and isinstance(a, sf.Shape)
    assert sf.volume(a) == pytest.approx(1000, rel=1e-9)
    assert str(live) == str(read)
    assert str(from_step(to_step(live))) == str(read)
