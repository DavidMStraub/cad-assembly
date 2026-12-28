"""The assembly tree: immutable nodes that place parts."""

from __future__ import annotations

import dataclasses
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple, TypedDict, Unpack

from ._color import Color, color
from ._location import Location
from ._product import Product
from .types import AssemblyDict

Path = str | tuple[str | int, ...]
"""Where a node is: ``"front/left"``, or ``("front", "left")`` for names that
contain a slash. In a tuple, a number is a position among the children."""


class AsRead(tuple["Node", ...]):
    """Children from a producer, whose names may repeat, as the protocol allows."""


class Changes(TypedDict, total=False):
    """What :meth:`Node.with_changes` can change."""

    part: Any
    name: str | None
    location: Location
    color: str | Sequence[float] | None
    children: Sequence[Node]
    product: Product | None


@dataclass(frozen=True, eq=False)
class Node:
    """A node of an assembly: a placed part, or children. Made by :func:`node`.

    Nodes are values. :meth:`with_changes`, :meth:`with_added` and
    :meth:`without` give a new tree and leave this one as it is. Two nodes are
    equal only if they are the same object, because parts have no general notion
    of equality.
    """

    part: Any = None
    """Any object with ``__cad_interface__``, from any library, as it is.

    It may be an assembly of another library. Here that is one part, and what
    is inside it appears only in what is exported.
    """
    name: str | None = None
    location: Location = Location()
    color: Color | None = None
    """``None`` means the parent's colour."""
    children: tuple[Node, ...] = ()
    product: Product | None = None
    """About the part, or about the assembly."""
    source: Node | None = None
    """The node that this one places, such as the axle that "front" stands for."""

    def __post_init__(self) -> None:
        if isinstance(self.part, Node):
            raise TypeError("use node() to place another node")
        if self.part is not None:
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
        if children and self.part is not None:
            raise ValueError(
                f"node {self.name!r} has a part, so it can't have children; "
                "make the part a child too"
            )
        if not read:
            _check_names(children)
        object.__setattr__(self, "children", children)

        source = self.source
        if source is not None and not (
            self.part is source.part
            and children is source.children
            and self.product == source.product
        ):
            # Changed here only, so it no longer places the same thing.
            changed = dataclasses.replace(
                source, part=self.part, children=children, product=self.product
            )
            object.__setattr__(self, "source", changed)

    # -- finding nodes --

    def __getitem__(self, path: Path) -> Node:
        """The node at a path: ``car["front/left"]``."""
        found = self
        for step in _steps(path):
            found = found.children[found._position(step)]
        return found

    def __contains__(self, path: Path) -> bool:
        try:
            self[path]
        except KeyError:
            return False
        return True

    __iter__ = None  # children, or all parts? `children` and `walk` say which

    def walk(self) -> Iterator[Placed]:
        """Every part in the tree, in its final place and colour, depth first.

        A part placed at several nodes appears once for each.
        """
        yield from _walk(self, (), Location(), None)

    def location_of(self, path: Path) -> Location:
        """The location of the node at a path in the whole tree.

        ``car["front/left"].location`` is relative to "front" instead. As in
        :meth:`walk`, the location of the top node is included.
        """
        found, location = self, self.location
        for step in _steps(path):
            found = found.children[found._position(step)]
            location = location * found.location
        return location

    def _position(self, step: str | int) -> int:
        if isinstance(step, int):
            if not 0 <= step < len(self.children):
                raise KeyError(
                    f"no child {step} in {self.name!r}, which has {len(self.children)}"
                )
            return step
        found = [i for i, child in enumerate(self.children) if child.name == step]
        if len(found) > 1:
            raise KeyError(
                f"several children are called {step!r}; use a position: {found}"
            )
        if not found:
            names = ", ".join(repr(c.name) for c in self.children if c.name) or "none"
            raise KeyError(f"no child called {step!r}; children: {names}")
        return found[0]

    # -- changing the tree --

    def with_changes(self, path: Path, /, **changes: Unpack[Changes]) -> Node:
        """A tree in which the node at ``path`` is different::

            car = car.with_changes("front/left", color="red")

        It takes the arguments of :func:`node`. Only this place changes: if the
        same axle is also at the rear, that one stays as it was. The path ``""``
        is the top node.
        """
        unknown = changes.keys() - Changes.__annotations__.keys()
        if unknown:
            raise TypeError(f"a node has no {', '.join(sorted(unknown))}")

        def change(n: Node) -> Node:
            part = changes.get("part")
            if isinstance(part, Node):
                return node(
                    part,
                    name=changes.get("name", n.name),
                    location=changes.get("location", n.location),
                    color=changes.get("color", n.color),
                    children=changes.get("children", ()),
                    product=changes.get("product"),
                )
            return dataclasses.replace(n, **changes)  # type: ignore[arg-type]

        return self._edit(_steps(path), change)

    def with_added(self, path: Path, /, *children: Node) -> Node:
        """A tree with more children in the assembly at ``path``::

            car = car.with_added("front", node(brake, name="brake"))

        The path ``""`` is the top node.
        """

        def add(n: Node) -> Node:
            names = {child.name for child in n.children}
            for child in children:
                if isinstance(child, Node) and child.name is not None:
                    if child.name in names:
                        raise ValueError(f"two siblings are called {child.name!r}")
                    names.add(child.name)
            return n._with_children([*n.children, *children])

        return self._edit(_steps(path), add)

    def without(self, path: Path, /) -> Node:
        """A tree without the node at ``path``, and what is inside it."""
        steps = _steps(path)
        if not steps:
            raise ValueError("a tree can't be without its top node")

        def remove(n: Node) -> Node:
            position = n._position(steps[-1])
            return n._with_children(
                [child for i, child in enumerate(n.children) if i != position]
            )

        return self._edit(steps[:-1], remove)

    def map_parts(self, f: Callable[[Any], Any], /) -> Node:
        """A tree in which every part is replaced by what ``f`` gives for it::

            live = import_step("car.step").map_parts(solidfunc.import_shape)

        ``f`` is called once for each part object, however many nodes place it,
        so parts and subassemblies that were shared still are. It can give a
        part of any library, or a node, which is then placed there. Names,
        locations, colours and product data stay. What only the part itself
        knows, such as the colours of single faces, is up to ``f``.

        An assembly of another library that is used as a part is given to ``f``
        whole. ``solidfunc.import_shape``, for one, fuses it into one shape.
        """
        # By id. The old tree keeps the old objects, so no id is reused.
        parts: dict[int, Any] = {}
        nodes: dict[int, Node] = {}
        inside: dict[int, tuple[Node, ...]] = {}

        def children(old: tuple[Node, ...]) -> tuple[Node, ...]:
            if id(old) not in inside:
                new = [mapped(child) for child in old]
                inside[id(old)] = AsRead(new) if isinstance(old, AsRead) else tuple(new)
            return inside[id(old)]

        def mapped(n: Node) -> Node:
            if id(n) not in nodes:
                nodes[id(n)] = change(n)
            return nodes[id(n)]

        def change(n: Node) -> Node:
            part = None
            if n.part is not None:
                if id(n.part) not in parts:
                    parts[id(n.part)] = f(n.part)
                part = parts[id(n.part)]
                if part is None:
                    raise TypeError(f"the function gave None for the part of {n!r}")
            if isinstance(part, Node):
                return node(
                    part,
                    name=n.name,
                    location=n.location,
                    color=n.color,
                    product=n.product,
                )
            return dataclasses.replace(
                n,
                part=part,
                children=children(n.children),
                source=None if n.source is None else mapped(n.source),
            )

        return mapped(self)

    def _edit(
        self, steps: tuple[str | int, ...], change: Callable[[Node], Node]
    ) -> Node:
        if not steps:
            return change(self)
        position = self._position(steps[0])
        children = list(self.children)
        old = children.pop(position)
        new = old._edit(steps[1:], change)
        if new.name not in (None, old.name) and any(
            child.name == new.name for child in children
        ):
            raise ValueError(f"two siblings are called {new.name!r}")
        children.insert(position, new)
        return self._with_children(children)

    def _with_children(self, children: Sequence[Node]) -> Node:
        read = isinstance(self.children, AsRead)
        return dataclasses.replace(
            self, children=AsRead(children) if read else tuple(children)
        )

    # -- for others --

    @property
    def _product_name(self) -> str | None:
        """What this is, as opposed to the name it has in this place."""
        if self.product is not None and self.product.name is not None:
            return self.product.name
        return self.name if self.source is None else self.source.name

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
    """Make a node: a placed part, or an assembly of ``children``.

    ``part`` can also be another node, which is then placed here. Its own
    location comes on top, and it keeps its colour and product data unless this
    call gives others.

    ``color`` takes ``"#rrggbb"``, a colour name or floats in [0, 1].
    Siblings must have different names, so that a path such as
    ``"chassis/wheel"`` names one node.
    """
    location = Location() if location is None else location
    if not isinstance(part, Node):
        return Node(
            part=part,
            name=name,
            location=location,
            color=color,  # type: ignore[arg-type]  # read by __post_init__
            children=tuple(children),
            product=product,
        )
    if children:
        raise ValueError("a node that places another node can't have children too")
    if not isinstance(location, Location):
        raise TypeError(f"a location must be a Location, not {type(location).__name__}")
    return Node(
        part=part.part,
        name=name,
        location=location * part.location,
        color=part.color if color is None else color,  # type: ignore[arg-type]
        children=part.children,
        product=part.product if product is None else product,
        source=part,
    )


class Placed(NamedTuple):
    """A part where it ends up: what a viewer or exporter needs."""

    path: tuple[str | int, ...]
    """Where it is: ``tree[path]`` is its node. A child without a name of its
    own is given by its position."""
    location: Location
    """The location in the whole tree."""
    color: Color | None
    """The colour, inherited from the nearest ancestor that has one."""
    part: Any
    node: Node


def _walk(
    n: Node,
    path: tuple[str | int, ...],
    parent: Location,
    inherited: Color | None,
) -> Iterator[Placed]:
    location = parent * n.location
    shown = inherited if n.color is None else n.color
    if n.part is not None:
        yield Placed(path, location, shown, n.part, n)
    names = Counter(child.name for child in n.children)
    for i, child in enumerate(n.children):
        alone = child.name is not None and names[child.name] == 1
        step = child.name if alone and child.name is not None else i
        yield from _walk(child, (*path, step), location, shown)


def _steps(path: Path) -> tuple[str | int, ...]:
    if isinstance(path, str):
        return tuple(path.split("/")) if path else ()
    if isinstance(path, tuple):
        return path
    raise TypeError(
        f"a path must be a str such as 'front/left' or a tuple, "
        f"not {type(path).__name__}"
    )


def _check_names(children: tuple[Node, ...]) -> None:
    seen: set[str] = set()
    for child in children:
        if child.name is None:
            continue
        if child.name in seen:
            raise ValueError(f"two siblings are called {child.name!r}")
        seen.add(child.name)
