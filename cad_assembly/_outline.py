"""A tree as something to look at: text for terminals, HTML for notebooks."""

from __future__ import annotations

from dataclasses import dataclass, field
from html import escape

from ._color import Color
from ._location import Location, numbers
from ._node import Node

MAX_CHILDREN = 50
"""How many children of one node are shown."""


@dataclass
class _Row:
    label: str
    details: list[str]
    own: Color | None
    """The colour set here."""
    shown: Color | None
    """The colour it has, its own or inherited."""
    inside: list[_Row] = field(default_factory=list)
    more: int = 0
    """How many children are left out."""
    repeated: bool = False
    """Whether what is inside was shown before."""

    @property
    def note(self) -> str:
        if self.repeated:
            return "(as above)"
        return f"… {self.more} more" if self.more else ""


def text(tree: Node) -> str:
    """One line for each node, with lines that show the nesting."""
    lines: list[str] = []

    def add(row: _Row, first: str, rest: str) -> None:
        color = [] if row.own is None else [_hex(row.own)]
        lines.append(first + "  ".join([row.label, *row.details, *color]))
        last = len(row.inside) - 1
        for i, child in enumerate(row.inside):
            if i < last or row.note:
                add(child, f"{rest}├─ ", f"{rest}│  ")
            else:
                add(child, f"{rest}└─ ", f"{rest}   ")
        if row.note:
            lines.append(f"{rest}└─ {row.note}")

    add(_row(tree, None, set()), "", "")
    return "\n".join(lines)


def html(tree: Node) -> str:
    """Nested lists that open and close, with a swatch of each colour."""

    def line(row: _Row) -> str:
        swatch = ""
        if row.shown is not None:
            swatch = (
                '<span style="display:inline-block;width:.8em;height:.8em;'
                "margin-right:.4em;border:1px solid #888;border-radius:2px;"
                f'background:{_hex(row.shown)}"></span>'
            )
        details = escape("  ".join(row.details))
        return (
            f"{swatch}<b>{escape(row.label)}</b> "
            f'<span style="opacity:.7;white-space:pre-wrap">{details}</span>'
        )

    def block(row: _Row, depth: int) -> str:
        if not row.inside and not row.note:
            return f'<div style="margin-left:1em">{line(row)}</div>'
        inside = "".join(block(child, depth + 1) for child in row.inside)
        if row.note:
            inside += f'<div style="margin-left:1em;opacity:.7">{row.note}</div>'
        opened = "" if row.repeated or depth > 2 else " open"
        return (
            f"<details{opened}><summary>{line(row)}</summary>"
            f'<div style="margin-left:1.2em">{inside}</div></details>'
        )

    return f"<div>{block(_row(tree, None, set()), 0)}</div>"


def _row(n: Node, inherited: Color | None, seen: set[int]) -> _Row:
    # `front → axle`: a node that only places a subassembly shares its line.
    label = _label(n)
    location, own = n.location, n.color
    products = [n.product]
    while isinstance(n.part, Node) and not n.children:
        n = n.part
        label += f" → {_label(n)}"
        location = location * n.location
        own = own if n.color is None else n.color
        products.append(n.product)

    details = []
    for product in products:
        if product is not None:
            known = [product.number or product.name or ""]
            known += [f"rev {product.revision}"] if product.revision else []
            if any(known):
                details.append(f"[{' '.join(filter(None, known))}]")
    details += _place(location)
    shown = inherited if own is None else own
    row = _Row(label, details, own, shown)

    children = ((n.part,) if isinstance(n.part, Node) else ()) + n.children
    if children and id(n) in seen:
        row.repeated = True
    else:
        seen.add(id(n))
        row.inside = [_row(child, shown, seen) for child in children[:MAX_CHILDREN]]
        row.more = max(0, len(children) - MAX_CHILDREN)
    return row


def _label(n: Node) -> str:
    if n.name is None:
        return "(unnamed)"
    return n.name if n.name.isprintable() else repr(n.name)


def _place(location: Location) -> list[str]:
    found = []
    if any(abs(x) > 1e-9 for x in location.origin):
        found.append(f"at {numbers(location.origin)}")
    axis, angle = location.axis_angle()
    if angle:
        names = {"(1, 0, 0)": "x", "(0, 1, 0)": "y", "(0, 0, 1)": "z"}
        about = names.get(numbers(axis), numbers(axis))
        found.append(f"turned {angle:.6g}° about {about}")
    return found


def _hex(color: Color) -> str:
    channels = [round(x * 255) for x in color]
    if channels[3] == 255:
        channels.pop()
    return "#" + "".join(f"{x:02x}" for x in channels)
