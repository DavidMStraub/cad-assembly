"""STEP files as text (ISO 10303-21): enough to merge and extend them.

Entities stay strings. Nothing here knows what they mean.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Mapping

# A string, a comment or anything else up to the semicolon. The possessive
# quantifiers keep this linear on large files.
_STATEMENT = re.compile(r"((?:[^';/]++|'[^']*+'|/\*.*?\*/|/)*+);", re.DOTALL)
_COMMENT = re.compile(r"('[^']*+')|/\*.*?\*/", re.DOTALL)
_ENTITY = re.compile(r"\s*#(\d+)\s*=\s*(.*\S)\s*", re.DOTALL)
_REFERENCE = re.compile(r"'[^']*+'|#(\d+)")
_KEYWORD = re.compile(r"\s*([A-Z0-9_]+)\s*\(")
_PUNCTUATION = re.compile(r"'[^']*+'|[(),]")


def read_entities(data: bytes) -> dict[int, str]:
    """The entities of a STEP file by number, such as ``PLANE('',#33)``."""
    # Part 21 is ASCII, but not every writer keeps to it. Latin-1 gives any
    # other bytes back unchanged.
    text = data.decode("latin-1")
    if not text.lstrip("\ufeff\xef\xbb\xbf \t\r\n").startswith("ISO-10303-21"):
        raise ValueError("not a STEP file: it doesn't start with ISO-10303-21")
    entities: dict[int, str] = {}
    in_data = False
    for match in _STATEMENT.finditer(text):
        statement = match[1]
        if "/*" in statement:
            statement = _COMMENT.sub(lambda m: m[1] or " ", statement)
        if in_data and (entity := _ENTITY.fullmatch(statement)):
            entities[int(entity[1])] = entity[2]
            continue
        section = statement.strip()
        if section == "REFERENCE":
            raise ValueError("STEP files that refer to other files aren't supported")
        in_data = section == "DATA" or section.startswith(("DATA(", "DATA ("))
        if section == "END-ISO-10303-21":
            return entities
    raise ValueError("the STEP file is cut off: it has no END-ISO-10303-21")


def keyword(entity: str) -> str:
    """The type of a simple entity; ``""`` for a complex one."""
    match = _KEYWORD.match(entity)
    return match[1] if match else ""


def by_kind(entities: Mapping[int, str]) -> defaultdict[str, list[int]]:
    """The numbers of the entities of each type, in the order of the file."""
    kinds: defaultdict[str, list[int]] = defaultdict(list)
    for number, entity in entities.items():
        kinds[keyword(entity)].append(number)
    return kinds


def arguments(entity: str) -> list[str]:
    """The arguments of a simple entity, or the members of a list, as text."""
    found: list[str] = []
    depth = 0
    start = 0
    for match in _PUNCTUATION.finditer(entity):
        token = match[0]
        if token == "(":
            depth += 1
            if depth == 1:
                start = match.end()
        elif token == ")":
            depth -= 1
            if depth == 0:
                last = entity[start : match.start()].strip()
                return [*found, last] if found or last else []
        elif token == "," and depth == 1:
            found.append(entity[start : match.start()].strip())
            start = match.end()
    raise ValueError(f"unbalanced parentheses in STEP entity: {entity[:80]}")


def reference(argument: str) -> int:
    """The number in ``#12``; 0 if the argument isn't a reference."""
    return int(argument[1:]) if argument.startswith("#") else 0


def record(entity: str, name: str) -> list[str]:
    """The arguments of one type in an entity, which may be a complex one."""
    match = re.search(rf"(?<![A-Z0-9_]){name}\s*\(", entity)
    if match is None:
        raise ValueError(f"expected {name}, not {entity[:80]}")
    return arguments(entity[match.start() :])


def mentioned(entity: str) -> list[int]:
    """The numbers of the entities that this one refers to."""
    return [int(n) for n in _REFERENCE.findall(entity) if n]


def schema(data: bytes) -> str:
    """The header's FILE_SCHEMA, as it is."""
    for match in _STATEMENT.finditer(data.decode("latin-1")):
        if keyword(match[1]) == "FILE_SCHEMA":
            return match[1].strip()
    raise ValueError("the STEP file doesn't name its schema")


def renumber(entity: str, numbers: Mapping[int, int]) -> str:
    """The entity with its references replaced, but not those inside strings."""

    def new(match: re.Match[str]) -> str:
        if match[1] is None:
            return match[0]
        try:
            return f"#{numbers[int(match[1])]}"
        except KeyError:
            raise ValueError(f"the STEP file has no entity {match[0]}") from None

    replace: Callable[[re.Match[str]], str] = new
    return _REFERENCE.sub(replace, entity)


def string(value: str) -> str:
    """A string literal, with characters outside ASCII encoded."""
    out = []
    for char in value:
        code = ord(char)
        if char in "'\\":
            out.append(char * 2)
        elif 32 <= code < 127:
            out.append(char)
        elif code <= 0xFFFF:
            out.append(f"\\X2\\{code:04X}\\X0\\")
        else:
            out.append(f"\\X4\\{code:08X}\\X0\\")
    return f"'{''.join(out)}'"


_ESCAPE = re.compile(
    r"\\X2\\([0-9A-F]*)\\X0\\|\\X4\\([0-9A-F]*)\\X0\\"
    r"|\\X\\([0-9A-F]{2})|\\S\\(.)|\\P[A-I]\\|(\\\\)|('')",
    re.DOTALL,
)


def unquote(literal: str) -> str:
    """The text of a string literal."""
    if len(literal) < 2 or literal[0] != "'" or literal[-1] != "'":
        raise ValueError(f"not a STEP string: {literal[:80]}")

    def plain(match: re.Match[str]) -> str:
        two, four, one, shifted, backslash, quote = match.groups()
        if two is not None:
            return bytes.fromhex(two).decode("utf-16-be")
        if four is not None:
            return bytes.fromhex(four).decode("utf-32-be")
        if one is not None:
            return chr(int(one, 16))
        if shifted is not None:
            return chr(ord(shifted) + 128)
        return "\\" if backslash else "'" if quote else ""

    text = re.sub(r"[\r\n]", "", literal[1:-1])
    try:
        # Not allowed, but common: UTF-8 as it is.
        text = text.encode("latin-1").decode("utf-8")
    except UnicodeDecodeError:
        pass
    return _ESCAPE.sub(plain, text)


def real(value: float) -> str:
    """A real literal, which needs a decimal point."""
    mantissa, _, exponent = repr(float(value) + 0.0).partition("e")
    if "." not in mantissa:
        mantissa += "."
    return f"{mantissa}E{int(exponent)}" if exponent else mantissa


def reals(values: tuple[float, ...]) -> str:
    return f"({','.join(real(v) for v in values)})"


def references(numbers: list[int]) -> str:
    return f"({','.join(f'#{n}' for n in numbers)})"
