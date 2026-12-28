"""Producing and consuming ``__cad_interface__`` dicts."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from ._color import color
from ._location import Location
from ._node import AsRead, Node, node
from ._product import Product
from .types import AssemblyDict, NodeDict, ProductDict, ShapeDict

VERSION: Final = 1


class OpaqueShape:
    """A shape read from a producer, kept as the dict it gave.

    It has no geometry of its own: it hands the same dict back to whoever
    asks, so the shape passes through an assembly unchanged.
    """

    def __init__(self, data: ShapeDict) -> None:
        _check_version(data)
        if data.get("type") != "shape":
            raise ValueError(f"not a shape dict: type {data.get('type')!r}")
        self._data = data

    @property
    def format(self) -> str:
        return self._data["format"]

    def __cad_interface__(self, *, accept: Sequence[str] | None = None) -> ShapeDict:
        _check_accept(accept)
        if accept is not None and self.format not in accept:
            raise ValueError(
                f"this shape is only available as {self.format!r}, "
                f"not as any of {list(accept)}"
            )
        return self._data

    def __repr__(self) -> str:
        return f"OpaqueShape(format={self.format!r})"


def to_cad_interface(
    tree: Node, *, accept: Sequence[str] | None = None
) -> AssemblyDict:
    """The tree as an ``AssemblyDict``.

    Each part is asked for its shape once, with ``accept`` passed through,
    however many nodes place it. What is inside a part that answers with an
    assembly becomes the node's children. Product data is added as an optional
    ``"cad_assembly:product"`` key, which the protocol doesn't define.
    """
    _check_accept(accept)
    shapes: list[ShapeDict] = []
    # By id(part); `kept` holds the parts so that no id is reused meanwhile.
    seen: dict[int, int | Node] = {}
    kept: list[Any] = []

    def emit(n: Node) -> NodeDict:
        shape: int | None = None
        part = n.part
        if part is not None:
            if id(part) not in seen:
                kept.append(part)
                given = part.__cad_interface__(accept=accept)
                if _check_version(given) == "assembly":
                    seen[id(part)] = from_cad_interface(given)
                else:
                    seen[id(part)] = len(shapes)
                    shapes.append(cast(ShapeDict, given))
            found = seen[id(part)]
            if isinstance(found, Node):
                n = placing(found, n)
            else:
                shape = found
        given_node: NodeDict = {
            "name": n.name,
            "location": n.location.matrix(),
            "color": n.color,
            "shape": shape,
            "children": [emit(child) for child in n.children],
        }
        product = n.product
        if n._product_name not in (None, n.name):
            product = dataclasses.replace(product or Product(), name=n._product_name)
        if product is not None:
            given_node["cad_assembly:product"] = _product_dict(product)
        return given_node

    root = emit(tree)
    return {"version": VERSION, "type": "assembly", "shapes": shapes, "root": root}


def placing(inner: Node, n: Node) -> Node:
    """A node like ``n``, whose part turned out to be the assembly ``inner``."""
    return node(
        inner, name=n.name, location=n.location, color=n.color, product=n.product
    )


def from_cad_interface(obj: Any, *, accept: Sequence[str] | None = None) -> Node:
    """Read any producer, or the dict it gave, into a tree.

    Shapes are kept as :class:`OpaqueShape` parts, one per entry in ``shapes``, so
    geometry the producer shared stays shared. A single shape becomes a node
    with that part. If a node has both a shape and children, its shape becomes
    one more child. Siblings may have the same name here, as the protocol
    allows; children given to :func:`node` or ``replace`` need different names.
    """
    _check_accept(accept)
    if isinstance(obj, Mapping):
        data = obj
    else:
        method = getattr(obj, "__cad_interface__", None)
        if not callable(method):
            raise TypeError(f"{type(obj).__name__} doesn't support __cad_interface__")
        data = method(accept=accept)
    if _check_version(data) == "shape":
        return Node(part=OpaqueShape(cast(ShapeDict, data)))
    assembly = cast(AssemblyDict, data)
    parts = [OpaqueShape(s) for s in assembly["shapes"]]

    def read(n: NodeDict) -> Node:
        index = n.get("shape")
        part = None
        if index is not None:
            if not 0 <= index < len(parts):
                raise ValueError(f"shape index {index} is out of range")
            part = parts[index]
        children = [read(child) for child in n.get("children", ())]
        if part is not None and children:
            children.insert(0, Node(part=part, name=n.get("name")))
            part = None
        raw = n.get("color")
        return Node(
            part=part,
            name=n.get("name"),
            location=Location.from_matrix(n["location"]),
            color=None if raw is None else color(raw),
            product=_read_product(n.get("cad_assembly:product")),
            children=AsRead(children),
        )

    return read(assembly["root"])


def _product_dict(product: Product) -> ProductDict:
    data: ProductDict = {}
    for key in ("name", "number", "revision", "description"):
        value = getattr(product, key)
        if value is not None:
            data[key] = value
    if product.properties:
        data["properties"] = dict(product.properties)
    return data


def _read_product(data: ProductDict | None) -> Product | None:
    if data is None:
        return None
    return Product(
        name=data.get("name"),
        number=data.get("number"),
        revision=data.get("revision"),
        description=data.get("description"),
        properties=data.get("properties", {}),
    )


def _check_accept(accept: Sequence[str] | None) -> None:
    if isinstance(accept, str):
        raise TypeError(f"accept must be a sequence of formats, such as [{accept!r}]")


def _check_version(data: Mapping[str, Any]) -> str:
    if not isinstance(data, Mapping):
        raise TypeError(
            f"__cad_interface__ must give a dict, not {type(data).__name__}"
        )
    if data.get("version") != VERSION:
        raise ValueError(
            f"unsupported __cad_interface__ version {data.get('version')!r}"
        )
    kind = data.get("type")
    if kind not in ("shape", "assembly"):
        raise ValueError(f"unknown __cad_interface__ type {kind!r}")
    return cast(str, kind)
