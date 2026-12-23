"""With real parts: solidfunc produces them and consumes the assembly."""

from __future__ import annotations

import pytest

from cad_assembly import Location, node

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
