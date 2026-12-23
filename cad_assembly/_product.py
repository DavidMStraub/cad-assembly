"""Product data: what a parts list or a PDM system needs to know about a part."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

Property = str | bool | int | float


@dataclass(frozen=True)
class Product:
    """Data about a part or an assembly, whichever its node describes.

    It belongs to the thing itself, not to one place where it is used::

        screw = Product(number="M8-20", revision="B", properties={"material": "A2"})
        node(part, name="left", product=screw)
    """

    name: str | None = None
    """What it is called, if not the same as its node."""
    number: str | None = None
    """The part number, which no other part or assembly may have."""
    revision: str | None = None
    description: str | None = None
    properties: Mapping[str, Property] = field(default_factory=dict)
    """Anything else, by name: strings, booleans, integers or floats."""

    def __post_init__(self) -> None:
        for what in ("name", "number", "revision", "description"):
            value = getattr(self, what)
            if value is not None and not isinstance(value, str):
                raise TypeError(
                    f"a product's {what} must be a str or None, "
                    f"not {type(value).__name__}"
                )
            if value == "":
                raise ValueError(f"a product's {what} can't be empty; use None")
        properties = dict(self.properties)
        for key, value in properties.items():
            if not isinstance(key, str):
                raise TypeError(
                    f"a property's name must be a str, not {type(key).__name__}"
                )
            if not key:
                raise ValueError("a property's name can't be empty")
            if not isinstance(value, str | bool | int | float):
                raise TypeError(
                    f"property {key!r} must be a str, bool, int or float, "
                    f"not {type(value).__name__}"
                )
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(f"property {key!r} must be finite")
        object.__setattr__(self, "properties", MappingProxyType(properties))

    def __hash__(self) -> int:
        properties = frozenset(self.properties.items())
        return hash(
            (self.name, self.number, self.revision, self.description, properties)
        )
