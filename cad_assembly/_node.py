"""The assembly tree: immutable nodes that place parts."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from ._color import Color, color
from ._location import Location
from ._product import Product
from .types import AssemblyDict


class AsRead(tuple["Node", ...]):
    """Children from a producer, whose names may repeat, as the protocol allows."""


@dataclass(frozen=True, eq=False)
class Node:
    """A node of an assembly: an optional part, placed, with children.

    ``part`` is any object with ``__cad_interface__``, from any library, kept
    as it is; or another ``Node``, a subassembly. A node may have both a part
    and children. Nodes are values: change one with :func:`dataclasses.replace`,
    which returns a new node. Two nodes are equal only if they are the same
    object, because parts have no general notion of equality.

    Build nodes with :func:`node`.
    """

    part: Any = None
    name: str | None = None
    location: Location = Location()
    color: Color | None = None
    """``None`` means the parent's colour."""
    children: tuple[Node, ...] = ()
    product: Product | None = None
    """About the part, or about the assembly if there are children or the part
    is a ``Node``."""

    def __post_init__(self) -> None:
        if self.part is not None and not isinstance(self.part, Node):
            if not callable(getattr(self.part, "__cad_interface__", None)):
                raise TypeError(
                    f"a part must support __cad_interface__ or be a Node, "
                    f"not {type(self.part).__name__}"
                )
        if self.name is not None and not isinstance(self.name, str):
            raise TypeError(
                f"a name must be a str or None, not {type(self.name).__name__}"
            )
        if not isinstance(self.location, Location):
            raise TypeError(
                f"a location must be a Location, not {type(self.location).__name__}"
            )
        if self.product is not None and not isinstance(self.product, Product):
            raise TypeError(
                f"product data must be a Product, not {type(self.product).__name__}"
            )
        if self.color is not None:
            object.__setattr__(self, "color", color(self.color))
        # Kept as they are, so that `replace` works on a node that was read.
        read = isinstance(self.children, AsRead)
        children = self.children if read else tuple(self.children)
        for child in children:
            if not isinstance(child, Node):
                raise TypeError(f"children must be Nodes, not {type(child).__name__}")
        if not read:
            _check_names(children)
        object.__setattr__(self, "children", children)

    def __truediv__(self, name: str) -> Node:
        """The child called ``name``: ``assembly / "chassis" / "wheel"``.

        A subassembly given as a part can be named or skipped: after
        ``node(axle, name="front")``, both ``front / "axle" / "left"``, as in the
        paths of :func:`walk`, and ``front / "left"`` work.
        """
        inner = self.part if isinstance(self.part, Node) else None
        inside = self.children if inner is None else (inner, *self.children)
        found = [child for child in inside if child.name == name]
        if not found and inner is not None:
            try:
                return inner / name
            except KeyError:
                inside += inner.children
        if not found:
            names = ", ".join(repr(c.name) for c in inside if c.name) or "none"
            raise KeyError(f"no child called {name!r}; children: {names}")
        if len(found) > 1:
            raise KeyError(f"several children are called {name!r}")
        return found[0]

    def __cad_interface__(self, *, accept: Sequence[str] | None = None) -> AssemblyDict:
        """This tree as an ``AssemblyDict``; each part gives its shape once."""
        from ._interface import to_cad_interface

        return to_cad_interface(self, accept=accept)

    def __str__(self) -> str:
        """The tree, one line for each node: ``print(assembly)``."""
        from ._outline import text

        return text(self)

    def _repr_html_(self) -> str:
        """The tree, as notebooks show it."""
        from ._outline import html

        return html(self)

    def __repr__(self) -> str:
        fields = []
        if self.name is not None:
            fields.append(f"name={self.name!r}")
        if self.part is not None:
            fields.append(f"part={type(self.part).__name__}")
        if self.children:
            fields.append(f"children={len(self.children)}")
        return f"Node({', '.join(fields)})"


def node(
    part: Any = None,
    *,
    name: str | None = None,
    location: Location | None = None,
    color: str | Sequence[float] | None = None,
    children: Sequence[Node] = (),
    product: Product | None = None,
) -> Node:
    """Make an assembly node.

    ``color`` takes ``"#rrggbb"``, a colour name or floats in [0, 1].
    Siblings must have different names, so that a path such as
    ``assembly / "chassis" / "wheel"`` names one node.
    """
    return Node(
        part=part,
        name=name,
        location=Location() if location is None else location,
        color=color,  # type: ignore[arg-type]  # read by __post_init__
        children=tuple(children),
        product=product,
    )


class Placed(NamedTuple):
    """A part where it ends up: what a viewer or exporter needs."""

    path: tuple[str | None, ...]
    """The names from the root down to the part's node."""
    location: Location
    """The world location."""
    color: Color | None
    """The colour, inherited from the nearest ancestor that has one."""
    part: Any


def walk(tree: Node) -> Iterator[Placed]:
    """Every part in the tree, at its world location, depth first.

    Subassemblies given as parts are walked into. A part placed at several
    nodes appears once for each.
    """
    yield from _walk(tree, (), Location(), None)


def _walk(
    tree: Node,
    path: tuple[str | None, ...],
    parent: Location,
    inherited: Color | None,
) -> Iterator[Placed]:
    path = path + (tree.name,)
    location = parent * tree.location
    shown = inherited if tree.color is None else tree.color
    if isinstance(tree.part, Node):
        yield from _walk(tree.part, path, location, shown)
    elif tree.part is not None:
        yield Placed(path, location, shown, tree.part)
    for child in tree.children:
        yield from _walk(child, path, location, shown)


def _check_names(children: tuple[Node, ...]) -> None:
    seen: set[str] = set()
    for child in children:
        if child.name is None:
            continue
        if child.name in seen:
            raise ValueError(f"two siblings are called {child.name!r}")
        seen.add(child.name)
