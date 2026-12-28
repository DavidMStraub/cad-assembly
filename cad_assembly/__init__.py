"""Assemblies of CAD parts from any library, without a geometry kernel.

An assembly is a tree of named, coloured, placed parts. The parts come from any
library that implements ``__cad_interface__`` and are kept as they are; this
package never looks inside them::

    from cad_assembly import Location, export_step, node

    wheel = ...      # a part from any CAD library
    axle = node(
        name="axle",
        children=[
            node(wheel, name="left", location=Location.translation(0, -50, 0)),
            node(wheel, name="right", location=Location.translation(0, 50, 0)),
        ],
    )
    axle["left"]    # the node called "left"
    export_step(axle, "axle.step")

The tree is itself a producer: ``axle.__cad_interface__()`` gives the assembly.
"""

from ._color import NAMED_COLORS, Color, color
from ._interface import OpaqueShape, from_cad_interface, to_cad_interface
from ._location import Location
from ._node import Node, Placed, node
from ._product import Product
from ._read import from_step, import_step
from ._step import export_step, to_step

__all__ = [
    "NAMED_COLORS",
    "Color",
    "Location",
    "Node",
    "OpaqueShape",
    "Placed",
    "Product",
    "color",
    "export_step",
    "from_cad_interface",
    "from_step",
    "import_step",
    "node",
    "to_cad_interface",
    "to_step",
]
