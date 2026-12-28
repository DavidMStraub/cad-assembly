"""Reading a STEP file into a tree.

Only the layer above the parts is understood: products, places, names, colours
and product data. Each part's geometry is copied, as text, to a file of its own.
"""

from __future__ import annotations

import re
import warnings
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from os import PathLike
from pathlib import Path
from typing import NamedTuple

from ._color import Color
from ._interface import OpaqueShape
from ._location import Location
from ._node import AsRead, Node, node
from ._part21 import (
    arguments,
    by_kind,
    keyword,
    mentioned,
    read_entities,
    record,
    reference,
    schema,
    unquote,
)
from ._product import Product, Property
from .types import ShapeDict

CURVES = {"GEOMETRIC_CURVE_SET", "GEOMETRIC_SET"}
COLORED = CURVES | {
    "BREP_WITH_VOIDS",
    "FACETED_BREP",
    "FACE_BASED_SURFACE_MODEL",
    "MANIFOLD_SOLID_BREP",
    "SHELL_BASED_SURFACE_MODEL",
}
"""What a colour is given to."""

_PREDEFINED: dict[str, tuple[float, float, float]] = {
    "red": (1, 0, 0),
    "green": (0, 1, 0),
    "blue": (0, 0, 1),
    "yellow": (1, 1, 0),
    "magenta": (1, 0, 1),
    "cyan": (0, 1, 1),
    "black": (0, 0, 0),
    "white": (1, 1, 1),
}
_PREFIXES = {".MILLI.": 1.0, ".CENTI.": 10.0, ".DECI.": 100.0, "$": 1000.0}
_PREFIXES |= {".MICRO.": 1e-3, ".KILO.": 1e6}
_LISTS = {
    # Entities that list things from many parts, and where they list them.
    "MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION": 1,
    "PRESENTATION_LAYER_ASSIGNMENT": 2,
    "PRODUCT_RELATED_PRODUCT_CATEGORY": 2,
}
_DATA = {
    "GENERAL_PROPERTY_ASSOCIATION",
    "PROPERTY_DEFINITION",
    "PROPERTY_DEFINITION_REPRESENTATION",
}

Route = tuple[int, ...]
"""Occurrences, from the top down."""


def import_step(path: str | PathLike[str]) -> Node:
    """Read a STEP file, so that other nodes can place it::

        gearbox = import_step("gearbox.step")
        node(gearbox, name="left", location=...)

    A part becomes one node, and an assembly a tree with its names, places,
    colours and product data. The file must have one top-level product.

    An assembly that has geometry of its own beside its components, as in files
    from Fusion, gets one more child with that geometry and the assembly's name.

    If the structure of a file isn't understood, the whole file becomes one part,
    with a warning: exporting still keeps what is in it, but the tree doesn't
    show it.

    A node gets a colour if all solids of its part have the same. Colours of
    single faces stay in the part's data.
    """
    return _import(Path(path).read_bytes(), str(path))


def from_step(data: bytes) -> Node:
    """Read the bytes of a STEP file into a tree. See :func:`import_step`."""
    if not isinstance(data, bytes):
        raise TypeError(f"STEP data must be bytes, not {type(data).__name__}")
    return _import(data, "the STEP data")


def _import(data: bytes, what: str) -> Node:
    try:
        entities = read_entities(data)
        kinds = by_kind(entities)
        root = find_product(entities, kinds)[0]
    except ValueError as error:
        raise ValueError(f"can't import {what}: {error}") from error
    try:
        return _File(data, entities, kinds, root).tree()
    except (ValueError, LookupError) as error:
        warnings.warn(
            f"{what} is imported as one part, because its structure can't be "
            f"read: {error}",
            stacklevel=3,
        )
        return Node(part=_shape(data))


def _shape(data: bytes) -> OpaqueShape:
    return OpaqueShape(ShapeDict(version=1, type="shape", format="step", data=data))


# ---- shared with the exporter ----


def find_product(
    entities: Mapping[int, str], kinds: Mapping[str, list[int]]
) -> tuple[int, int, int, int]:
    """The definition, representation, formation and product of a part's file.

    A file with several products must have one that uses the others.
    """
    shapes = _shapes(entities, kinds)
    used = {
        reference(arguments(entities[number])[4])
        for number in kinds.get("NEXT_ASSEMBLY_USAGE_OCCURRENCE", ())
    }
    top = [definition for definition in shapes if definition not in used]
    if len(top) != 1:
        raise ValueError(
            f"a part's STEP file must have one top-level product, not {len(top)}"
        )
    definition = top[0]
    representation = shapes[definition][1]
    if len(arguments(entities.get(representation, "()"))) != 3:
        raise ValueError("can't read the shape representation in a part's STEP file")
    formation = reference(arguments(entities[definition])[2])
    product = reference(arguments(entities[formation])[2])
    return definition, representation, formation, product


def _shapes(
    entities: Mapping[int, str], kinds: Mapping[str, list[int]]
) -> dict[int, tuple[int, int]]:
    """By product definition: its shape, and the representation of that."""
    shapes: dict[int, tuple[int, int]] = {}
    for number in kinds.get("SHAPE_DEFINITION_REPRESENTATION", ()):
        shape, representation = map(reference, arguments(entities[number]))
        of = entities.get(shape, "")
        if keyword(of) == "PRODUCT_DEFINITION_SHAPE":
            definition = reference(arguments(of)[2])
            found = keyword(entities.get(definition, ""))
            if found.startswith("PRODUCT_DEFINITION"):
                shapes.setdefault(definition, (shape, representation))
    return shapes


def read_properties(
    entities: Mapping[int, str], kinds: Mapping[str, list[int]]
) -> dict[int, dict[str, tuple[int, Property]]]:
    """By product definition: its properties, with the entity of each value."""
    general = {
        reference(arguments(entities[number])[3])
        for number in kinds.get("GENERAL_PROPERTY_ASSOCIATION", ())
    }
    found: defaultdict[int, dict[str, tuple[int, Property]]] = defaultdict(dict)
    for number in kinds.get("PROPERTY_DEFINITION_REPRESENTATION", ()):
        attribute, holder = map(reference, arguments(entities[number]))
        if attribute not in general:
            continue
        name, _, definition = arguments(entities[attribute])
        items = arguments(arguments(entities[holder])[1])
        if len(items) != 1 or name in ("$", "''"):
            continue
        item = entities[reference(items[0])]
        value: Property
        match keyword(item):
            case "DESCRIPTIVE_REPRESENTATION_ITEM":
                value = unquote(arguments(item)[1])
            case "BOOLEAN_REPRESENTATION_ITEM":
                value = arguments(item)[1] == ".T."
            case "INTEGER_REPRESENTATION_ITEM":
                value = int(float(arguments(item)[1]))
            case "REAL_REPRESENTATION_ITEM":
                value = float(arguments(item)[1])
            case _:
                continue
        key = unquote(name)
        found[reference(definition)][key] = (reference(items[0]), value)
    return found


# ---- the file ----


class _Occurrence(NamedTuple):
    name: str | None
    child: int
    location: Location


class _Override(NamedTuple):
    path: Route
    items: set[int]
    color: Color


class _File:
    """The structure of a file. Anything unexpected raises an error."""

    def __init__(
        self,
        data: bytes,
        entities: dict[int, str],
        kinds: defaultdict[str, list[int]],
        root: int,
    ) -> None:
        self.data = data
        self.entities = entities
        self.kinds = kinds
        self.root = root
        self.shapes = _shapes(entities, kinds)
        self.related = self._related()
        self.links = self._links()
        """By representation: the entities that connect it to its product, or to
        another representation of the same shape."""
        self.occurrences: dict[int, _Occurrence] = {}
        self.inside: defaultdict[int, list[int]] = defaultdict(list)
        self.relations: dict[int, int] = {}
        """The occurrence that each placing relationship belongs to."""
        self._read_occurrences()
        self.bodies: dict[int, int] = {}
        """Parts made up here for the geometry that an assembly has beside its
        components, and the assembly of each."""
        self._add_bodies()
        self.instance_styles: set[int] = set()
        """Entities that colour occurrences, not parts."""

    def tree(self) -> Node:
        properties = read_properties(self.entities, self.kinds)
        ids = [arguments(self.entities[number])[0] for number in self.kinds["PRODUCT"]]
        order = self._order()
        leaves = [
            d
            for d in order
            if d in self.bodies or (not self.inside[d] and self._has_geometry(d))
        ]
        closures = {leaf: self._part_entities(leaf) for leaf in leaves}
        colors, special = self._colors(closures)
        if self.inside[self.root]:
            data = self._split(closures)
        else:
            data = dict.fromkeys(leaves, self.data)

        made: dict[int, Node] = {}
        for definition in order:
            of = self.bodies.get(definition, definition)
            name, product = self._describe(of, ids, properties[of])
            if definition in self.bodies:
                product = None  # it is the assembly's
            if definition in data:
                made[definition] = Node(
                    part=_shape(data[definition]), name=name, product=product
                )
                continue
            children = []
            for number in self.inside[definition]:
                o = self.occurrences[number]
                child = made[o.child]
                same = o.name is None or o.name == child.name
                children.append(
                    # One node is enough if the occurrence has no other name.
                    Node(
                        child.part,
                        child.name,
                        o.location,
                        colors.get(number),
                        child.children,
                        child.product,
                    )
                    if same
                    else node(
                        child,
                        name=o.name,
                        location=o.location,
                        color=colors.get(number),
                    )
                )
            made[definition] = Node(
                name=name, children=AsRead(children), product=product
            )
        top = made[self.root]
        top = Node(
            top.part, top.name, top.location, colors.get(0), top.children, top.product
        )
        for route, color in special.items():
            above = [self.root, *(self.occurrences[n].child for n in route)]
            place = tuple(
                self.inside[definition].index(number)
                for definition, number in zip(above, route, strict=False)
            )
            top = top.with_changes(place, color=color)
        return top

    # -- structure --

    def _related(self) -> defaultdict[int, set[int]]:
        """Representations of the same shape, such as one that holds the axes."""
        related: defaultdict[int, set[int]] = defaultdict(set)
        for number in self.kinds["SHAPE_REPRESENTATION_RELATIONSHIP"]:
            a, b = map(reference, arguments(self.entities[number])[2:4])
            related[a].add(b)
            related[b].add(a)
        return related

    def _links(self) -> defaultdict[int, list[int]]:
        links: defaultdict[int, list[int]] = defaultdict(list)
        for kind, place in (
            ("SHAPE_DEFINITION_REPRESENTATION", 1),
            ("SHAPE_REPRESENTATION_RELATIONSHIP", 2),
        ):
            for number in self.kinds[kind]:
                links[reference(arguments(self.entities[number])[place])].append(number)
        return links

    def _representations(self, definition: int) -> set[int]:
        found: set[int] = set()
        waiting = [self.shapes[definition][1]] if definition in self.shapes else []
        while waiting:
            representation = waiting.pop()
            if representation not in found:
                found.add(representation)
                waiting += self.related[representation]
        return found

    def _has_geometry(self, definition: int) -> bool:
        return any(
            keyword(self.entities[reference(item)]) != "AXIS2_PLACEMENT_3D"
            for representation in self._representations(definition)
            for item in arguments(arguments(self.entities[representation])[1])
        )

    def _read_occurrences(self) -> None:
        placed: dict[int, int] = {}
        for number in self.kinds["CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"]:
            relation, shape = map(reference, arguments(self.entities[number]))
            usage = reference(arguments(self.entities[shape])[2])
            placed[usage] = relation
        for number in self.kinds["NEXT_ASSEMBLY_USAGE_OCCURRENCE"]:
            _, name, _, above, below = arguments(self.entities[number])[:5]
            if number not in placed:
                raise ValueError(f"nothing places occurrence #{number}")
            parent, child = reference(above), reference(below)
            relation = placed[number]
            text = None if name == "$" else unquote(name) or None
            if text is not None and text.startswith("=>["):
                text = None  # made up by OpenCASCADE
            location = self._place(relation, parent, child)
            self.occurrences[number] = _Occurrence(text, child, location)
            self.inside[parent].append(number)
            self.relations[relation] = number

    def _add_bodies(self) -> None:
        new = max(self.entities) + 1
        for assembly in [d for d, inside in self.inside.items() if inside]:
            if self._has_geometry(assembly):
                self.bodies[new] = assembly
                self.occurrences[new] = _Occurrence(None, new, Location())
                self.inside[assembly].insert(0, new)
                new += 1

    def _place(self, relation: int, parent: int, child: int) -> Location:
        entity = self.entities[relation]
        ends = record(entity, "REPRESENTATION_RELATIONSHIP")
        operator = record(entity, "REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION")
        first, second = map(reference, ends[2:4])
        transform = self.entities[reference(operator[0])]
        if keyword(transform) != "ITEM_DEFINED_TRANSFORMATION":
            raise ValueError(f"unknown kind of placement #{relation}")
        a, b = map(reference, arguments(transform)[2:4])
        in_first, in_second = self._items(first), self._items(second)
        if not (a in in_first and b in in_second) and a in in_second and b in in_first:
            a, b = b, a  # against the standard, but HOOPS Exchange writes this
        below, above = self._representations(child), self._representations(parent)
        if first in below and second in above:
            start, end = self._axes(a, first), self._axes(b, second)
        elif first in above and second in below:
            start, end = self._axes(b, second), self._axes(a, first)
        else:
            raise ValueError(f"placement #{relation} doesn't fit its occurrence")
        return end * start.inverse()

    def _items(self, representation: int) -> set[int]:
        items = arguments(arguments(self.entities[representation])[1])
        return {reference(item) for item in items}

    def _axes(self, number: int, representation: int) -> Location:
        entity = self.entities[number]
        if keyword(entity) != "AXIS2_PLACEMENT_3D":
            raise ValueError(f"unknown kind of axes #{number}")
        _, point, z, x = arguments(entity)
        scale = self._millimetres(representation)
        z_dir = self._numbers(z) if z != "$" else (0.0, 0.0, 1.0)
        if x != "$":
            x_dir: Sequence[float] = self._numbers(x)
        else:
            along_x = abs(z_dir[1]) + abs(z_dir[2]) < 1e-12
            x_dir = (0.0, 1.0, 0.0) if along_x else (1.0, 0.0, 0.0)
        return Location.frame([scale * v for v in self._numbers(point)], z_dir, x_dir)

    def _numbers(self, argument: str) -> list[float]:
        values = arguments(arguments(self.entities[reference(argument)])[1])
        return [float(v) for v in values]

    def _millimetres(self, representation: int) -> float:
        """The length unit of a representation."""
        context = self.entities[reference(arguments(self.entities[representation])[2])]
        for number in arguments(record(context, "GLOBAL_UNIT_ASSIGNED_CONTEXT")[0]):
            if "LENGTH_UNIT" in self.entities[reference(number)]:
                return self._unit(reference(number))
        raise ValueError(f"no length unit in representation #{representation}")

    def _unit(self, number: int) -> float:
        entity = self.entities[number]
        if "CONVERSION_BASED_UNIT" in entity:
            factor = reference(record(entity, "CONVERSION_BASED_UNIT")[1])
            measure = self.entities[factor]
            name = "LENGTH_MEASURE_WITH_UNIT"
            if name not in measure:
                name = "MEASURE_WITH_UNIT"
            value, unit = record(measure, name)
            return float(arguments(value)[0]) * self._unit(reference(unit))
        prefix, unit_name = record(entity, "SI_UNIT")
        if unit_name != ".METRE." or prefix not in _PREFIXES:
            raise ValueError(f"unknown length unit #{number}")
        return _PREFIXES[prefix]

    def _order(self) -> list[int]:
        """The products that the root uses, each after those inside it."""
        order: list[int] = []
        state: dict[int, bool] = {}

        def visit(definition: int) -> None:
            if state.get(definition) is False:
                raise ValueError("a product contains itself")
            if definition not in state:
                state[definition] = False
                for number in self.inside[definition]:
                    visit(self.occurrences[number].child)
                state[definition] = True
                order.append(definition)

        visit(self.root)
        return order

    def _describe(
        self,
        definition: int,
        ids: list[str],
        properties: Mapping[str, tuple[int, Property]],
    ) -> tuple[str | None, Product | None]:
        formation = self.entities[reference(arguments(self.entities[definition])[2])]
        revision, _, of = arguments(formation)[:3]
        id_, name, description, _ = arguments(self.entities[reference(of)])

        def text(argument: str) -> str | None:
            return None if argument == "$" else unquote(argument) or None

        label, number = text(name), text(id_)
        if ids.count(id_) > 1 or number is None:
            number = None
        elif label is None:
            label, number = number, None
        elif re.fullmatch(re.escape(label) + r"(-\d+)?", number):
            number = None  # only the name again, perhaps made unique
        product = Product(
            number=number,
            revision=text(revision),
            description=text(description),
            properties={key: value for key, (_, value) in properties.items()},
        )
        return label, None if product == Product() else product

    # -- parts --

    def _closure(self, start: Iterable[int]) -> set[int]:
        found: set[int] = set()
        waiting = list(start)
        while waiting:
            number = waiting.pop()
            if number not in found:
                found.add(number)
                waiting += mentioned(self.entities[number])
        return found

    def _part_entities(self, definition: int) -> set[int]:
        """What describes one product: its data and its geometry."""
        definition = self.bodies.get(definition, definition)
        shape = self.shapes.get(definition, (definition, 0))[0]
        representations = self._representations(definition)
        start = {definition, shape, *representations}
        for representation in representations:
            for number in self.links[representation]:
                entity = self.entities[number]
                if keyword(entity) == "SHAPE_DEFINITION_REPRESENTATION":
                    if reference(arguments(entity)[0]) != shape:
                        continue
                start.add(number)
        return self._closure(start)

    def _split(self, closures: Mapping[int, set[int]]) -> dict[int, bytes]:
        """A file for each part, with everything that only concerns that part.

        That includes what refers to the part without being referred to, such as
        the colours of faces. What concerns several parts is left out, except
        for lists, which are divided.
        """
        owners: dict[int, int] = {}  # 0 for several parts
        for leaf, closure in closures.items():
            for number in closure:
                owners[number] = 0 if number in owners else leaf
        structure = set(self.occurrences) | set(self.relations) | self.instance_styles
        for definition in self._order():
            if definition not in closures and definition not in self.bodies.values():
                for number in self._part_entities(definition):
                    if number in owners:
                        owners[number] = 0
                    else:
                        structure.add(number)
        lists = {n for kind in _LISTS for n in self.kinds[kind]}

        data = {n for kind in _DATA for n in self.kinds[kind]}

        # For the rest: the parts it refers to, directly or not. -1 is not a part.
        concerns: dict[int, frozenset[int]] = {}
        opened: set[int] = set()
        for first in self.entities:
            waiting = [first]
            while waiting:
                number = waiting[-1]
                if number in concerns:
                    waiting.pop()
                elif number in structure or number in lists:
                    concerns[number] = frozenset({-1})
                elif number in owners:
                    owner = owners[number]
                    concerns[number] = frozenset({owner} if owner else ())
                else:
                    refers = mentioned(self.entities[number])
                    todo = [n for n in refers if n not in concerns]
                    if todo and number in opened:
                        raise ValueError("entities refer to each other in a circle")
                    elif todo:
                        opened.add(number)
                        waiting += todo
                    else:
                        concerns[number] = frozenset().union(
                            *(concerns[n] for n in refers)
                        )
        about: defaultdict[int, set[int]] = defaultdict(set)
        for number, found in concerns.items():
            if number not in owners and len(found) == 1:
                leaf = next(iter(found))
                if leaf not in self.bodies or number not in data:
                    about[leaf].add(number)

        # Once for the whole file, which can have thousands of parts.
        protocols = set(self.kinds["APPLICATION_PROTOCOL_DEFINITION"])
        header = (
            "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION((''),'2;1');\n"
            "FILE_NAME('','',(''),(''),'cad-assembly','cad-assembly','');\n"
            f"{schema(self.data)};\nENDSEC;\nDATA;\n"
        )
        order = {number: i for i, number in enumerate(self.entities)}
        divided = []
        for number in lists:
            fields = arguments(self.entities[number])
            place = _LISTS[keyword(self.entities[number])]
            members = [(reference(m), m) for m in arguments(fields[place])]
            others = [f for i, f in enumerate(fields) if i != place]
            extras = self._closure(mentioned(",".join(others)))
            divided.append((number, fields, place, members, extras))

        result = {}
        for leaf, closure in closures.items():
            chosen = closure | self._closure(about[leaf] | protocols)
            texts = {number: self.entities[number] for number in chosen}
            if leaf in self.bodies:
                texts |= self._without_data(self.bodies[leaf])
            for number, fields, place, members, extras in divided:
                kept = [text for member, text in members if member in chosen]
                if kept:
                    for extra in extras:
                        texts.setdefault(extra, self.entities[extra])
                    changed = [*fields]
                    changed[place] = f"({','.join(kept)})"
                    kind = keyword(self.entities[number])
                    texts[number] = f"{kind}({','.join(changed)})"
            body = "".join(
                f"#{n}={texts[n]};\n" for n in sorted(texts, key=order.__getitem__)
            )
            text = f"{header}{body}ENDSEC;\nEND-ISO-10303-21;\n"
            result[leaf] = text.encode("latin-1")
        return result

    def _without_data(self, assembly: int) -> dict[int, str]:
        """The product of an assembly's own geometry, which only has its name."""
        formation = reference(arguments(self.entities[assembly])[2])
        fields = arguments(self.entities[formation])
        product = reference(fields[2])
        _, name, _, context = arguments(self.entities[product])
        fields[:2] = ["''", "''"]
        return {
            formation: f"{keyword(self.entities[formation])}({','.join(fields)})",
            product: f"PRODUCT({name},{name},'',{context})",
        }

    # -- colours --

    def _colors(
        self, closures: Mapping[int, set[int]]
    ) -> tuple[dict[int, Color], dict[Route, Color]]:
        """The colour of each occurrence, where 0 is the root; and exceptions.

        An assembly that is used several times is read once, but the colours in
        it may depend on what is above it. Then they go further up, as far as
        they have to. If they can't, because only some parts of the assembly
        differ, the parts are listed as exceptions.
        """
        solids = {
            leaf: {n for n in closure if self._solid(n)}
            for leaf, closure in closures.items()
        }
        base, overrides = self._styles(solids)

        wanted: dict[int, dict[Route, Color | None]] = {}

        def visit(definition: int, path: Route) -> None:
            if definition in solids:
                color = base.get(definition)
                best = 0
                for path_, items, its in overrides[definition]:
                    if (
                        len(path_) > best
                        and path[-len(path_) :] == path_
                        and items >= solids[definition]
                    ):
                        best, color = len(path_), its
                wanted.setdefault(path[-1] if path else 0, {})[path] = color
            for number in self.inside[definition]:
                visit(self.occurrences[number].child, (*path, number))

        visit(self.root, ())
        final = {
            route: color for some in wanted.values() for route, color in some.items()
        }
        found: dict[int, Color] = {}
        # From the parts up: assemblies come after what is inside them.
        for definition in self._order():
            above: dict[Route, set[Color | None]] = defaultdict(set)
            for number in self.inside[definition]:
                needed = wanted.get(number, {})
                colors = set(needed.values())
                if len(colors) == 1 and None not in colors:
                    found[number] = needed[next(iter(needed))]  # type: ignore[assignment]
                    continue
                for path, color in needed.items():
                    above[path[:-1]].add(color)
            for path, some in above.items():
                if len(some) > 1:
                    return self._simple_colors(base, final)
                key = path[-1] if path else 0
                wanted.setdefault(key, {})[path] = next(iter(some))
        top = wanted.get(0, {}).get(())
        if top is not None:
            found[0] = top
        return found, {}

    def _simple_colors(
        self, base: Mapping[int, Color], final: Mapping[Route, Color | None]
    ) -> tuple[dict[int, Color], dict[Route, Color]]:
        """Each part has its own colour, except where it has another."""
        colors = {
            number: base[occurrence.child]
            for number, occurrence in self.occurrences.items()
            if occurrence.child in base
        }
        return colors, {
            route: color
            for route, color in final.items()
            if color is not None and route and color != colors.get(route[-1])
        }

    def _solid(self, number: int) -> bool:
        entity = self.entities[number]
        kind = keyword(entity)
        return kind in COLORED or (
            not kind and any(f"{name}(" in entity for name in COLORED)
        )

    def _styles(
        self, solids: Mapping[int, set[int]]
    ) -> tuple[dict[int, Color], dict[int, list[_Override]]]:
        """The colour of each part, and those of its uses that differ."""
        where = {}
        for number in self.kinds["SHAPE_DEFINITION_REPRESENTATION"]:
            shape, representation = map(reference, arguments(self.entities[number]))
            where[representation] = reference(arguments(self.entities[shape])[2])
        own: dict[int, Color] = {}
        uses: defaultdict[tuple[Route, Color], set[int]] = defaultdict(set)
        parts = {solid: leaf for leaf, items in solids.items() for solid in items}
        for kind in (
            "STYLED_ITEM",
            "OVER_RIDING_STYLED_ITEM",
            "CONTEXT_DEPENDENT_OVER_RIDING_STYLED_ITEM",
        ):
            for number in self.kinds[kind]:
                fields = arguments(self.entities[number])
                item = reference(fields[2])
                paths: list[Route] = []
                context = 0
                for style in arguments(fields[1]):
                    entity = self.entities[reference(style)]
                    if keyword(entity) == "PRESENTATION_STYLE_BY_CONTEXT":
                        context = reference(arguments(entity)[1])
                        usage = where.get(context, 0)
                        if usage in self.occurrences or self._is_chain(usage):
                            paths.append(self._path(usage))
                            self.instance_styles |= {reference(style), context}
                if kind.startswith("CONTEXT"):
                    relations = map(reference, arguments(fields[4]))
                    paths.append(tuple(self.relations[r] for r in relations))
                if paths:
                    self.instance_styles.add(number)
                color = self._color(fields[1], item)
                if item not in parts or color is None:
                    continue
                for path in paths:
                    path = self._reach(path, parts[item])
                    if path:
                        uses[path, color].add(item)
                if not paths and not context:
                    own[item] = color
        base = {}
        overrides: dict[int, list[_Override]] = {leaf: [] for leaf in solids}
        for leaf, items in solids.items():
            colors = {own.get(item) for item in items}
            if len(colors) == 1 and (color := colors.pop()) is not None:
                base[leaf] = color
        for (path, color), items in uses.items():
            leaf = self.occurrences[path[-1]].child
            overrides[leaf].append(_Override(path, items, color))
        return base, overrides

    def _is_chain(self, usage: int) -> bool:
        entity = self.entities.get(usage, "")
        return keyword(entity) == "SPECIFIED_HIGHER_USAGE_OCCURRENCE"

    def _path(self, usage: int) -> Route:
        if not self._is_chain(usage):
            return (usage,)
        upper, next_ = map(reference, arguments(self.entities[usage])[6:8])
        return (*self._path(upper), *self._path(next_))

    def _reach(self, path: Route, leaf: int) -> Route:
        """The path down to the part.

        For three or more levels, OpenCASCADE names a path that ends one level
        above it, and leaves the full path beside that.
        """
        if self.occurrences[path[-1]].child == leaf:
            return path
        for number in self.kinds["SPECIFIED_HIGHER_USAGE_OCCURRENCE"]:
            longer = self._path(number)
            if longer[: len(path)] == path and len(longer) == len(path) + 1:
                if self.occurrences[longer[-1]].child == leaf:
                    return longer
        return ()

    def _color(self, styles: str, item: int) -> Color | None:
        """The colour in a list of styles, for a surface or a curve."""
        curve = keyword(self.entities[item]) in CURVES
        rgb: tuple[float, ...] | None = None
        alpha = 1.0
        waiting = [reference(style) for style in arguments(styles)]
        while waiting:
            entity = self.entities[waiting.pop()]
            kind = keyword(entity)
            if kind == "PRESENTATION_STYLE_BY_CONTEXT":
                waiting += mentioned(arguments(entity)[0])
            elif kind == "COLOUR_RGB":
                rgb = tuple(float(v) for v in arguments(entity)[1:4])
            elif kind == "DRAUGHTING_PRE_DEFINED_COLOUR":
                rgb = _PREDEFINED.get(unquote(arguments(entity)[0]).lower(), rgb)
            elif kind == "SURFACE_STYLE_TRANSPARENT":
                alpha = 1 - float(arguments(entity)[0])
            elif kind != ("SURFACE_STYLE_USAGE" if curve else "CURVE_STYLE"):
                waiting += mentioned(entity)
        if rgb is None:
            return None
        r, g, b, a = (min(1.0, max(0.0, v)) for v in (*rgb, alpha))
        return (r, g, b, a)
