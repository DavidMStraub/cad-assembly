"""Writing an assembly as one STEP file (ISO 10303-242).

Each part gives its own STEP file, which is merged as it is. Only the layer
above it is written here: products and their data, places, names and colours.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping
from os import PathLike
from pathlib import Path
from typing import Any, NamedTuple

from ._color import Color
from ._interface import from_cad_interface, placing
from ._location import Location
from ._node import Node
from ._part21 import (
    arguments,
    by_kind,
    keyword,
    read_entities,
    real,
    reals,
    reference,
    references,
    renumber,
    string,
)
from ._product import Product, Property
from ._read import COLORED, CURVES, find_product, read_properties

_HEADER = """\
ISO-10303-21;
HEADER;
FILE_DESCRIPTION(({practice}),'2;1');
FILE_NAME({name},'',(''),(''),'cad-assembly','cad-assembly','');
FILE_SCHEMA(('AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF \
{{ 1 0 10303 442 1 1 4 }}'));
ENDSEC;
DATA;
"""
_PRACTICE = "CAx-IF Rec.Pracs.---User Defined Attributes---1.7---2020-08-25"
"""Says how the properties are written, as that document asks."""
_FOOTER = "ENDSEC;\nEND-ISO-10303-21;\n"


def export_step(tree: Node, path: str | PathLike[str]) -> None:
    """Write the assembly to a STEP file. See :func:`to_step`."""
    Path(path).write_bytes(to_step(tree))


def to_step(tree: Node) -> bytes:
    """The assembly as a STEP file, in AP242 and millimetres.

    Every part must give ``"step"`` through ``__cad_interface__``. It is asked
    once, and its geometry is in the file once, however many nodes place it.

    A node becomes an occurrence with the node's name. What it places is a
    product, so ``node(axle, name="front")`` is the occurrence "front" of the
    product "axle". A part's product gets the name of the nodes that hold it if
    they agree, and otherwise keeps the one from its own file.

    A part has the colours that ``walk`` gives. Where they depend on a node three
    or more levels above it, OpenCASCADE's reader ignores the difference and
    shows the part's most frequent colour.

    ``node(..., product=...)`` sets the part number, the revision, the
    description and other properties. What it leaves out stays as it is in the
    part's own file.

    The same tree gives the same bytes: the file has no time stamp.
    """
    if not isinstance(tree, Node):
        raise TypeError(f"expected a Node, not {type(tree).__name__}")
    products = _Products()
    tree, root = products.root(tree)
    if not products.parts:
        raise ValueError("the assembly has no parts to export")
    writer = _Writer()
    writer.write(products, root, tree)
    header = _HEADER.format(
        practice=string(_PRACTICE if writer.has_properties else ""),
        name=string(tree.name or ""),
    )
    lines = [f"#{i}={entity};\n" for i, entity in enumerate(writer.entities, 1)]
    return (header + "".join(lines) + _FOOTER).encode("latin-1")


# ---- the tree as products and occurrences ----


class _Occurrence(NamedTuple):
    """One use of a product in an assembly."""

    name: str | None
    location: Location
    product: int


class _Part(NamedTuple):
    data: bytes
    names: set[str | None]
    """The names of the nodes that hold the part."""
    products: set[Product]
    """The product data of those nodes: one at most."""


class _Assembly(NamedTuple):
    """Without colours, which belong to a place and not to the product."""

    name: str | None
    product: Product | None
    occurrences: tuple[_Occurrence, ...]


class _Products:
    """The distinct products of a tree, each after the products it uses."""

    def __init__(self) -> None:
        self.items: list[_Part | _Assembly] = []
        self.parts: dict[int, int | Node] = {}
        """By ``id`` of the part: its product, or the tree it gave."""
        self._kept: list[Any] = []  # so that no id is reused
        self._resolved: dict[int, Node] = {}
        self._defined: dict[int, int] = {}
        self._equal: dict[tuple[bytes, Product | None, str | None], int] = {}
        self._assemblies: dict[_Assembly, int] = {}

    def root(self, tree: Node) -> tuple[Node, int]:
        """The tree to write, and its product, which has no occurrence.

        Its location goes into those of its components. A single part that is
        moved therefore needs an assembly around it.
        """
        tree = self._resolve(tree)
        if tree.part is not None and tree.location != Location():
            tree = Node(name=tree.name, children=(tree,))
        if tree.part is not None:
            return tree, self._part(tree, tree.name or tree._product_name)
        inside = [
            o._replace(location=tree.location * o.location)
            for o in map(self._occurrence, self.children(tree))
        ]
        data = tree.product
        name = tree.name if data is None or data.name is None else data.name
        return tree, self._assembly(name or tree._product_name, data, inside)

    def children(self, n: Node) -> Iterator[Node]:
        return map(self._resolve, n.children)

    def _resolve(self, n: Node) -> Node:
        """The node, with children if its part turns out to be an assembly."""
        if n.part is None:
            return n
        if id(n) not in self._resolved:
            given = self._read(n)
            self._kept.append(n)
            self._resolved[id(n)] = placing(given, n) if isinstance(given, Node) else n
        return self._resolved[id(n)]

    def _read(self, n: Node) -> int | Node:
        """The product of a node's part, or a tree if it is an assembly."""
        part = n.part
        if id(part) not in self.parts:
            self._kept.append(part)
            read = from_cad_interface(part, accept=["step"])
            if read.part is None:
                self.parts[id(part)] = read
            else:
                shape = read.part.__cad_interface__(accept=["step"])
                # Importing a file twice gives equal parts, which are one product.
                numbered = n.product is not None and n.product.number is not None
                name = None if numbered else n._product_name
                same = (shape["data"], n.product, name)
                if same not in self._equal:
                    self.items.append(_Part(shape["data"], set(), set()))
                    self._equal[same] = len(self.items) - 1
                self.parts[id(part)] = self._equal[same]
        return self.parts[id(part)]

    def _part(self, n: Node, name: str | None) -> int:
        product = self._read(n)
        assert isinstance(product, int)
        item = self.items[product]
        assert isinstance(item, _Part)
        item.names.add(name)
        if n.product is not None:
            item.products.add(n.product)
        if len(item.products) > 1:
            raise ValueError(
                f"node {n.name!r} gives a part other product data than another "
                "node does; a different product needs its own part object"
            )
        return product

    def _occurrence(self, n: Node) -> _Occurrence:
        return _Occurrence(n.name, n.location, self._define(n))

    def _define(self, n: Node) -> int:
        """The product a node stands for, whatever its place and colour."""
        if n.part is not None:
            return self._part(n, n._product_name)
        definition = n.source or n
        if id(definition) not in self._defined:
            self._kept.append(definition)
            self._defined[id(definition)] = self._assembly(
                n._product_name, n.product, map(self._occurrence, self.children(n))
            )
        return self._defined[id(definition)]

    def _assembly(
        self, name: str | None, product: Product | None, inside: Iterable[_Occurrence]
    ) -> int:
        """Equal assemblies are one product, also if their nodes are copies."""
        assembly = _Assembly(name, product, tuple(inside))
        if assembly not in self._assemblies:
            self.items.append(assembly)
            self._assemblies[assembly] = len(self.items) - 1
        return self._assemblies[assembly]


# ---- products and occurrences as STEP entities ----


class _Defined(NamedTuple):
    """The entities of a written product."""

    definition: int
    representation: int
    context: int
    origin: int
    """An identity placement in the representation."""
    colored: list[tuple[int, str]]
    """The solids, or what else can have a colour, and their types."""
    styled: dict[int, list[int]]
    """The styles that a part's own file gives to them."""


_Use = tuple[tuple[int, ...], Color | None]
"""The occurrences from the root down to a part, and the colour it has there."""


class _Writer:
    def __init__(self) -> None:
        self.entities: list[str] = []
        self.has_properties = False
        self._ids: set[str] = set()
        self._styles: dict[tuple[Color, bool], int] = {}
        self._usages: dict[tuple[int, ...], int] = {}
        self._relations: dict[int, int] = {}
        """What places each occurrence's shape in that of its assembly."""
        self._chains: dict[tuple[int, ...], int] = {}
        self._ends: dict[int, tuple[int, int]] = {}
        """The assembly and the component of each occurrence."""

        add = self.add
        self.application = add(
            "APPLICATION_CONTEXT('managed model based 3d engineering')"
        )
        add(
            "APPLICATION_PROTOCOL_DEFINITION('international standard',"
            f"'ap242_managed_model_based_3d_engineering',2014,#{self.application})"
        )
        self.product_context = add(
            f"PRODUCT_CONTEXT('',#{self.application},'mechanical')"
        )
        self.definition_context = add(
            "PRODUCT_DEFINITION_CONTEXT("
            f"'part definition',#{self.application},'design')"
        )
        mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
        rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
        sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
        accuracy = add(
            f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-7),#{mm},"
            "'distance_accuracy_value','confusion accuracy')"
        )
        self.context = add(
            "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
            f"GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{accuracy}))"
            f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{mm},#{rad},#{sr}))"
            "REPRESENTATION_CONTEXT('','3D'))"
        )
        self.origin = self.placement(Location())

    def add(self, entity: str) -> int:
        self.entities.append(entity)
        return len(self.entities)

    def write(self, products: _Products, root: int, tree: Node) -> None:
        for item in products.items:
            data = _data(item)
            if data is not None and data.number is not None:
                number = string(data.number)
                if number in self._ids:
                    raise ValueError(
                        f"two different products have the number {data.number!r}; "
                        "give one of them another number, or use the same part or "
                        "subassembly for both"
                    )
                self._ids.add(number)

        written: list[_Defined] = []
        inside: dict[int, list[tuple[int, _Occurrence]]] = {}
        for index, item in enumerate(products.items):
            if isinstance(item, _Part):
                written.append(self.part(item))
            else:
                defined, usages = self.assembly(item, written)
                written.append(defined)
                inside[index] = list(zip(usages, item.occurrences, strict=True))

        uses: defaultdict[int, list[_Use]] = defaultdict(list)

        def visit(
            n: Node, product: int, path: tuple[int, ...], inherited: Color | None
        ) -> None:
            shown = inherited if n.color is None else n.color
            if product not in inside:
                uses[product].append((path, shown))
                return
            # Equal assemblies have their children in the same order.
            for child, (usage, occurrence) in zip(
                products.children(n), inside[product], strict=True
            ):
                visit(child, occurrence.product, (*path, usage), shown)

        visit(tree, root, (), None)
        for product, found in uses.items():
            self.colors(written[product], found)

    # -- products --

    def part(self, part: _Part) -> _Defined:
        """Merge a part's file, and name its product."""
        source = read_entities(part.data)
        kinds = by_kind(source)
        definition, representation, formation, product = find_product(source, kinds)
        data = _data(part)

        origin = self.placement(Location())
        # One application context for the whole file: this one's.
        numbers: dict[int, int] = {}
        merged: list[int] = []
        for number, entity in source.items():
            kind = keyword(entity)
            if kind == "APPLICATION_CONTEXT":
                numbers[number] = self.application
            elif kind != "APPLICATION_PROTOCOL_DEFINITION":
                merged.append(number)
                numbers[number] = len(self.entities) + len(merged)

        given = {} if data is None else dict(data.properties)
        values: dict[int, str] = {}
        """New values for the properties that the file has already."""
        for key, (item, _) in (
            read_properties(source, kinds).get(definition, {}).items()
        ):
            if key in given:
                values[item] = _property(key, given.pop(key))
        colored: list[tuple[int, str]] = []
        styled: defaultdict[int, list[int]] = defaultdict(list)
        context = 0
        for number in merged:
            entity = values.get(number) or renumber(source[number], numbers)
            kind = keyword(entity)
            if kind == "PRODUCT":
                own = number == product
                entity = self.renamed(
                    entity, part.names if own else set(), data if own else None
                )
            elif number == formation and data is not None and data.revision:
                rest = ",".join(arguments(entity)[1:])
                entity = f"{kind}({string(data.revision)},{rest})"
            elif number == representation:
                label, items, in_context = arguments(entity)
                members = ",".join([*arguments(items), f"#{origin}"])
                entity = f"{kind}({label},({members}),{in_context})"
                context = reference(in_context)
            elif kind in COLORED:
                colored.append((numbers[number], kind))
            elif not kind:
                solid = next((k for k in COLORED if f"{k}(" in entity), None)
                if solid is not None:
                    colored.append((numbers[number], solid))
            elif kind == "STYLED_ITEM":
                # First, because it is the one that others override.
                styled[reference(arguments(entity)[2])].insert(0, numbers[number])
            elif kind.endswith("OVER_RIDING_STYLED_ITEM"):
                styled[reference(arguments(entity)[2])].append(numbers[number])
            self.add(entity)
        self.properties(given, numbers[definition], context)
        return _Defined(
            numbers[definition],
            numbers[representation],
            context,
            origin,
            colored,
            styled,
        )

    def renamed(self, entity: str, names: set[str | None], data: Product | None) -> str:
        """A product with a unique id and its data.

        Without a name of its own, it gets the one its nodes agree on, if any.
        """
        data = data or Product()
        own_id, own_name, description, contexts = arguments(entity)
        if data.name is not None:
            names = {data.name}
        if data.description is not None:
            description = string(data.description)
        name = own_name if own_name not in ("$", "''") else own_id
        if len(names) == 1 and (given := next(iter(names))):
            name = string(given)
        if name in ("$", "''"):
            name = "'Part'"
        # An id that isn't just the name again is a part number: keep it.
        same = own_id in ("$", "''", own_name)
        if data.number is not None:
            unique = string(data.number)
        else:
            unique = self.unique(name if same else own_id)
        return f"PRODUCT({unique},{name},{description},{contexts})"

    def unique(self, text: str) -> str:
        """Importers may take products with the same id for the same product."""
        candidate, count = text, 1
        while candidate in self._ids:
            count += 1
            candidate = f"{text[:-1]}-{count}'"
        self._ids.add(candidate)
        return candidate

    def assembly(
        self, item: _Assembly, written: list[_Defined]
    ) -> tuple[_Defined, list[int]]:
        add = self.add
        data = item.product or Product()
        name = string(data.name or item.name or "Assembly")
        number = self.unique(name) if data.number is None else string(data.number)
        about = string(data.description or "")
        product = add(f"PRODUCT({number},{name},{about},(#{self.product_context}))")
        add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{product}))")
        revision = string(data.revision or "")
        formation = add(f"PRODUCT_DEFINITION_FORMATION({revision},'',#{product})")
        definition = add(
            f"PRODUCT_DEFINITION('design','',#{formation},#{self.definition_context})"
        )
        self.properties(data.properties, definition, self.context)
        shape = add(f"PRODUCT_DEFINITION_SHAPE('','',#{definition})")
        places = [self.placement(o.location) for o in item.occurrences]
        representation = add(
            f"SHAPE_REPRESENTATION({name},{references([self.origin, *places])},"
            f"#{self.context})"
        )
        add(f"SHAPE_DEFINITION_REPRESENTATION(#{shape},#{representation})")

        usages = []
        for count, (occurrence, place) in enumerate(
            zip(item.occurrences, places, strict=True), 1
        ):
            child = written[occurrence.product]
            usage = add(
                f"NEXT_ASSEMBLY_USAGE_OCCURRENCE('{definition}.{count}',"
                f"{string(occurrence.name or '')},'',"
                f"#{definition},#{child.definition},$)"
            )
            move = add(f"ITEM_DEFINED_TRANSFORMATION('','',#{child.origin},#{place})")
            relation = add(
                "(REPRESENTATION_RELATIONSHIP('','',"
                f"#{child.representation},#{representation})"
                f"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#{move})"
                "SHAPE_REPRESENTATION_RELATIONSHIP())"
            )
            placed = add(
                f"PRODUCT_DEFINITION_SHAPE('Placement','Placement of an item',#{usage})"
            )
            add(f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#{relation},#{placed})")
            self._ends[usage] = (definition, child.definition)
            self._usages[(usage,)] = placed
            self._relations[usage] = relation
            usages.append(usage)
        return (
            _Defined(definition, representation, self.context, self.origin, [], {}),
            usages,
        )

    def properties(
        self, properties: Mapping[str, Property], definition: int, context: int
    ) -> None:
        """User defined attributes, as the document in the header describes."""
        add = self.add
        for key, value in properties.items():
            self.has_properties = True
            name = string(key)
            text = _property(key, value)
            general = add(f"GENERAL_PROPERTY('',{name},$)")
            attribute = add(f"PROPERTY_DEFINITION({name},$,#{definition})")
            add(f"GENERAL_PROPERTY_ASSOCIATION('',$,#{general},#{attribute})")
            holder = add(f"REPRESENTATION('',(#{add(text)}),#{context})")
            add(f"PROPERTY_DEFINITION_REPRESENTATION(#{attribute},#{holder})")

    def placement(self, location: Location) -> int:
        r = location.rows
        point = self.add(f"CARTESIAN_POINT('',{reals(location.origin)})")
        z = self.add(f"DIRECTION('',{reals((r[0][2], r[1][2], r[2][2]))})")
        x = self.add(f"DIRECTION('',{reals((r[0][0], r[1][0], r[2][0]))})")
        return self.add(f"AXIS2_PLACEMENT_3D('',#{point},#{z},#{x})")

    # -- colours --

    def colors(self, part: _Defined, uses: list[_Use]) -> None:
        """Colour a part, and the occurrences that show it differently.

        The part itself gets the most frequent colour. If it has none
        somewhere, it stays as it is, because an occurrence can add a colour
        but not take one away.
        """
        counts = Counter(color for _, color in uses)
        base = None if None in counts else counts.most_common(1)[0][0]
        items: list[int] = []
        own = {item: styles[0] for item, styles in part.styled.items()}
        if base is not None:
            for item, kind in part.colored:
                look = self.look(base, kind in CURVES)
                for styled in part.styled.get(item, ()):
                    self.recolor(styled, look)
                if item not in own:
                    style = self.add(f"PRESENTATION_STYLE_ASSIGNMENT((#{look}))")
                    own[item] = self.add(f"STYLED_ITEM('color',(#{style}),#{item})")
                    items.append(own[item])

        def override(uses: list[_Use], depth: int) -> None:
            """Colour the uses that share their last ``depth`` occurrences."""
            colors = {color for _, color in uses}
            if len(colors) > 1:
                groups: defaultdict[int, list[_Use]] = defaultdict(list)
                for use in uses:
                    groups[use[0][-depth - 1]].append(use)
                for group in groups.values():
                    override(group, depth + 1)
                return
            path, color = uses[0]
            if color is None or color == base:
                return
            where = self.add(
                f"SHAPE_REPRESENTATION('',(#{part.origin}),#{part.context})"
            )
            usage = self.usage(path[len(path) - depth :])
            self.add(f"SHAPE_DEFINITION_REPRESENTATION(#{usage},#{where})")
            # Written twice, because readers know one form or the other: the older
            # one, by context, is what OpenCASCADE reads and writes. The CAx-IF
            # recommends the newer one, by a path through the assembly.
            relations = references([self._relations[u] for u in path[-depth:]])
            for item, kind in part.colored:
                look = self.look(color, kind in CURVES)
                style = self.add(f"PRESENTATION_STYLE_BY_CONTEXT((#{look}),#{where})")
                older = self.add(
                    f"OVER_RIDING_STYLED_ITEM('overriding color',(#{style}),"
                    f"#{item},#{own[item]})"
                    if item in own
                    else f"STYLED_ITEM('color',(#{style}),#{item})"
                )
                style = self.add(f"PRESENTATION_STYLE_ASSIGNMENT((#{look}))")
                newer = self.add(
                    "CONTEXT_DEPENDENT_OVER_RIDING_STYLED_ITEM('overriding color',"
                    f"(#{style}),#{item},#{own.get(item, older)},{relations})"
                )
                items.extend([older, newer])

        override(uses, 0)
        if items:
            self.add(
                "MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',"
                f"{references(items)},#{part.context})"
            )

    def usage(self, path: tuple[int, ...]) -> int:
        """The shape of a part as used along a path of occurrences."""
        if path not in self._usages:
            self._usages[path] = self.add(
                f"PRODUCT_DEFINITION_SHAPE('','',#{self.chain(path)})"
            )
        return self._usages[path]

    def chain(self, path: tuple[int, ...]) -> int:
        """The occurrence at the end of a path, seen from its start."""
        if len(path) == 1:
            return path[0]
        if path not in self._chains:
            upper = self.chain(path[:-1])
            first, last = self._ends[path[0]][0], self._ends[path[-1]][1]
            name = "/".join(map(str, path))
            self._chains[path] = self.add(
                f"SPECIFIED_HIGHER_USAGE_OCCURRENCE('{name}','','',"
                f"#{first},#{last},$,#{upper},#{path[-1]})"
            )
        return self._chains[path]

    def recolor(self, styled: int, look: int) -> None:
        """Change a colour from a part's file, and keep where it applies."""
        entity = self.entities[styled - 1]
        name, styles, *rest = arguments(entity)
        new = []
        for style in arguments(styles):
            old = self.entities[reference(style) - 1]
            if keyword(old) == "PRESENTATION_STYLE_BY_CONTEXT":
                where = arguments(old)[1]
                changed = f"PRESENTATION_STYLE_BY_CONTEXT((#{look}),{where})"
            else:
                changed = f"PRESENTATION_STYLE_ASSIGNMENT((#{look}))"
            new.append(self.add(changed))
        fields = ",".join([name, references(new), *rest])
        self.entities[styled - 1] = f"{keyword(entity)}({fields})"

    def look(self, color: Color, curve: bool) -> int:
        """The style of a surface or a curve in a colour."""
        if (color, curve) in self._styles:
            return self._styles[color, curve]
        add = self.add
        r, g, b, alpha = color
        rgb = add(f"COLOUR_RGB('',{real(r)},{real(g)},{real(b)})")
        if curve:
            font = add("DRAUGHTING_PRE_DEFINED_CURVE_FONT('continuous')")
            style = add(f"CURVE_STYLE('',#{font},POSITIVE_LENGTH_MEASURE(0.1),#{rgb})")
        else:
            fill = add(f"FILL_AREA_STYLE_COLOUR('',#{rgb})")
            area = add(f"FILL_AREA_STYLE('',(#{fill}))")
            sides = [add(f"SURFACE_STYLE_FILL_AREA(#{area})")]
            if alpha < 1:
                clear = add(f"SURFACE_STYLE_TRANSPARENT({real(1 - alpha)})")
                sides.append(
                    add(
                        "SURFACE_STYLE_RENDERING_WITH_PROPERTIES("
                        f".NORMAL_SHADING.,#{rgb},(#{clear}))"
                    )
                )
            side = add(f"SURFACE_SIDE_STYLE('',{references(sides)})")
            style = add(f"SURFACE_STYLE_USAGE(.BOTH.,#{side})")
        self._styles[color, curve] = style
        return style


def _property(key: str, value: Property) -> str:
    name = string(key)
    if isinstance(value, str):
        return f"DESCRIPTIVE_REPRESENTATION_ITEM({name},{string(value)})"
    if isinstance(value, bool):
        return f"BOOLEAN_REPRESENTATION_ITEM({name},.{'FT'[value]}.)"
    if isinstance(value, int):
        # The document in the header asks for the decimal point here.
        return f"INTEGER_REPRESENTATION_ITEM({name},{value:d}.)"
    return f"REAL_REPRESENTATION_ITEM({name},{real(value)})"


def _data(item: _Part | _Assembly) -> Product | None:
    if isinstance(item, _Assembly):
        return item.product
    return next(iter(item.products), None)
