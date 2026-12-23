"""The ``__cad_interface__`` dict types (cad-interface SPEC.md, version 1)."""

from __future__ import annotations

from typing import Any, Literal, NotRequired, TypedDict


class ShapeDict(TypedDict):
    version: Literal[1]
    type: Literal["shape"]
    format: str
    data: Any
    brep_version: NotRequired[int]


class ProductDict(TypedDict, total=False):
    """Not in the specification: an optional key that this package adds."""

    name: str
    number: str
    revision: str
    description: str
    properties: dict[str, str | bool | int | float]


NodeDict = TypedDict(
    "NodeDict",
    {
        "name": str | None,
        "location": list[list[float]],
        "color": tuple[float, float, float, float] | None,
        "shape": int | None,
        "children": list["NodeDict"],
        # The prefix says that it is ours, not the specification's.
        "cad_assembly:product": NotRequired[ProductDict],
    },
)


class AssemblyDict(TypedDict):
    version: Literal[1]
    type: Literal["assembly"]
    shapes: list[ShapeDict]
    root: NodeDict


InterfaceDict = ShapeDict | AssemblyDict
