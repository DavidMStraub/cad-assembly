"""A fake producer: parts that only know how to describe themselves."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class Part:
    """A producer of ``__cad_interface__`` with fake STEP and BREP payloads."""

    def __init__(self, label: str, formats: Sequence[str] = ("step", "brep_binary")):
        self.label = label
        self.formats = list(formats)
        self.calls: list[Sequence[str] | None] = []

    def __cad_interface__(
        self, *, accept: Sequence[str] | None = None
    ) -> dict[str, Any]:
        if isinstance(accept, str):
            raise TypeError("accept must not be a str")
        self.calls.append(accept)
        wanted = self.formats if accept is None else accept
        for fmt in wanted:
            if fmt in self.formats:
                shape: dict[str, Any] = {
                    "version": 1,
                    "type": "shape",
                    "format": fmt,
                    "data": f"{fmt}:{self.label}".encode(),
                }
                if fmt.startswith("brep"):
                    shape["brep_version"] = 1
                return shape
        raise ValueError(f"none of {accept} is supported")


class ForeignAssembly:
    """Another library's assembly: two copies of one part, one red."""

    def __init__(self) -> None:
        self.part = Part("bolt")

    def __cad_interface__(
        self, *, accept: Sequence[str] | None = None
    ) -> dict[str, Any]:
        shape = self.part.__cad_interface__(accept=accept)
        identity = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
        moved = [[1.0, 0, 0, 5], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
        leaf = {"location": identity, "shape": 0, "children": []}
        return {
            "version": 1,
            "type": "assembly",
            "shapes": [shape],
            "root": {
                "name": "bolts",
                "location": identity,
                "color": None,
                "shape": None,
                "children": [
                    {**leaf, "name": "bolt", "color": (1.0, 0.0, 0.0, 1.0)},
                    # Duplicate names are allowed by the protocol.
                    {**leaf, "name": "bolt", "color": None, "location": moved},
                ],
            },
        }
