"""Structured racks (ADR-0040): straight runs cut into bays, levels and slots, and their
location codes.

A structured rack is a rectangle along an axis: from its `origin`, `length` metres
along `theta` and `depth` metres to its left. Its first side faces the right of its
direction. The client's editor preview (`frontend/packages/engine/src/floormesh/racks.ts`)
works runs and codes out the same way: both pass `contracts/editing/racks.json`.

Codes come from a pattern of named parts (`{aisle:02}-{column:02}-{level}{slot?}`),
the rack's numbering, and codes set by hand for positions (`bay/level/slot/side`,
counted from 1 from the run's start and its first side), which survive any change of
the pattern or the numbering.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Final, Literal

import shapely
from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveFloat, PositiveInt

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel

RackType = Literal["pallet", "shelving"]

BAY_WIDTHS: Final[dict[str, float]] = {"pallet": 2.7, "shelving": 1.0}
"""Default bay widths by rack type (metres)."""

MAX_LEVELS: Final = 30
MAX_SLOTS: Final = 20
MAX_BAYS: Final = 1000
"""Bays of one run: a hundred metres of half-metre bays is far below it."""

MAX_CODE: Final = 64
"""Characters of a location code."""

_SAME: Final = 1e-6


class RackStructure(ContractModel):
    """How a structured rack is built (ADR-0040), carried by its scene primitive.

    Its run is a rectangle from `origin`, where its first bay starts on its front side,
    `length` metres along `theta` and `depth` metres to the left.
    """

    type: RackType
    """`pallet`: beams at each level; `shelving`: shelves."""

    origin: Vec2
    theta: float
    """The run's direction, radians counter-clockwise from +x."""

    length: PositiveFloat
    """Metres along `theta`."""

    depth: PositiveFloat
    """Both sides together, for a double-sided rack."""

    bays: PositiveInt = Field(le=MAX_BAYS)
    """Equal bays along the run."""

    slots: PositiveInt = Field(le=MAX_SLOTS)
    """Slots per bay, on each level and side."""

    sides: Literal[1, 2]
    """Two: back to back, each half the depth; the first on the right of `theta`."""

    levels: tuple[NonNegativeFloat, ...] = Field(min_length=1, max_length=MAX_LEVELS)
    """Each level's bottom, from the rack's base: the first one is 0."""

    codes: tuple[Annotated[str, Field(max_length=MAX_CODE)], ...] = ()
    """Each slot's location code, by side, bay, level and slot from the run's start (see
    `slot_index`); an empty string for a slot without a location. None without a pattern."""


class Run(BaseModel):
    """A straight run: a rectangle from `origin`, `length` along `theta`, `depth` to its left."""

    model_config = ConfigDict(frozen=True)

    origin: Vec2
    theta: float
    length: float
    depth: float

    def polygon(self) -> shapely.Polygon:
        """The run's rectangle, counter-clockwise."""
        ux, uy = math.cos(self.theta), math.sin(self.theta)
        nx, ny = -uy, ux
        x, y = self.origin
        return shapely.Polygon(
            [
                (x, y),
                (x + ux * self.length, y + uy * self.length),
                (x + ux * self.length + nx * self.depth, y + uy * self.length + ny * self.depth),
                (x + nx * self.depth, y + ny * self.depth),
            ]
        )


def run_of_segment(start: Vec2, end: Vec2, depth: float) -> Run | None:
    """The run of a centre line from `start` to `end`, `depth` wide; `None` if it has no length."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = math.hypot(dx, dy)
    if length < _SAME:
        return None
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    origin = (start[0] - nx * depth / 2, start[1] - ny * depth / 2)
    return _rounded(origin, math.atan2(dy, dx), length, depth)


def run_of_polygon(polygon: shapely.Polygon) -> Run | None:
    """The rectangle around a footprint along its longest edge (counter-clockwise ring).

    Of edges as long, the one pointing most along +x, then +y, wins: a rectangle drawn
    along x runs left to right, its front at the bottom.
    """
    points: list[Vec2] = [(x, y) for x, y, *_ in polygon.exterior.coords][:-1]
    if not polygon.exterior.is_ccw:
        points.reverse()
    edges = [(points[i], points[(i + 1) % len(points)]) for i in range(len(points))]
    longest = max((math.dist(a, b) for a, b in edges), default=0.0)
    if longest < _SAME:
        return None

    def preference(edge: tuple[Vec2, Vec2]) -> tuple[float, float]:
        (ax, ay), (bx, by) = edge
        return ((bx - ax) / longest, (by - ay) / longest)

    a, b = max((e for e in edges if math.dist(*e) >= longest - _SAME), key=preference)
    ux, uy = (b[0] - a[0]) / longest, (b[1] - a[1]) / longest
    nx, ny = -uy, ux
    along = [(x - a[0]) * ux + (y - a[1]) * uy for x, y in points]
    across = [(x - a[0]) * nx + (y - a[1]) * ny for x, y in points]
    u, v = min(along), min(across)
    depth = max(across) - v
    if depth < _SAME:
        return None
    origin = (a[0] + ux * u + nx * v, a[1] + uy * u + ny * v)
    return _rounded(origin, math.atan2(uy, ux), max(along) - u, depth)


def level_bottoms(heights: tuple[float, ...]) -> tuple[tuple[float, ...], float]:
    """Each level's bottom from the rack's base, and the rack's height."""
    bottoms: list[float] = []
    top = 0.0
    for height in heights:
        bottoms.append(round(top, 3))
        top += height
    return tuple(bottoms), round(top, 3)


def bays_of(length: float, bay_width: float) -> int:
    """Equal bays as close to `bay_width` as the run allows (halves round up, as in the client)."""
    return max(1, min(MAX_BAYS, math.floor(length / bay_width + 0.5)))


def _rounded(origin: Vec2, theta: float, length: float, depth: float) -> Run:
    return Run(
        origin=(round(origin[0], 3) + 0.0, round(origin[1], 3) + 0.0),
        theta=round(theta, 6) + 0.0,
        length=round(length, 3),
        depth=round(depth, 3),
    )


# --- location codes ------------------------------------------------------------------------

Numbering = Literal["forward", "reverse", "serpentine"]
"""How columns are counted: along the run, from its end, or along it on the first side and
back on the second, the numbers going on (a walk around the rack)."""

PARTS: Final = ("aisle", "rack", "column", "bay", "level", "slot", "side")
"""`column` and `bay` are the same number."""

_PART = re.compile(r"\{(?P<name>[a-z]+)(?::(?P<spec>[^{}?]*))?(?P<optional>\?)?\}")
_SPEC = re.compile(r"^(?:0[1-9]|[Aa])?$")
_POSITION = re.compile(r"^\s*(\d+)/(\d+)/(\d+)(?:/([12]))?\s*=(.*)$")

PATTERN_PROBLEMS: Final = {
    "patternEmpty": "the pattern is empty",
    "patternUnknownPart": "unknown part {{{part}}}: use {parts}",
    "patternFormat": "{{{part}:{format}}}: a format is 0N (zero-padded) or A (letters)",
    "patternBrace": "a brace outside a part: parts are like {{level}} or {{column:02}}",
    "patternNoPart": "the pattern has no part: every slot would get the same code",
}
"""What can be wrong with a code pattern, in English (`str.format`): the build says it of
the rack whose pattern it is, as a phrase (`floormesh.mapping.generators.phrases`)."""

CODE_PROBLEMS: Final = {
    "codesNotList": "codes: {value!r} is not a list",
    "codeNotSlot": "codes: {item!r} is not bay/level/slot/side=code",
    "codeNoSlot": "no slot {slot} for its code {code!r}",
    "codeTooLong": "code {code!r}... longer than {max} characters: left out",
    "codesShared": "codes given to several slots: {codes}",
    "codesSharedMore": "codes given to several slots: {codes} and {more} more",
}
"""What can be wrong with a rack's codes, in English, said of the rack as `PATTERN_PROBLEMS`
are."""


class PatternError(ValueError):
    """A code pattern that cannot be read: what is wrong (`what`, a key of
    `PATTERN_PROBLEMS`) and the values it names, for the build to say it of its rack."""

    def __init__(self, what: str, /, **values: object) -> None:
        super().__init__(PATTERN_PROBLEMS[what].format(**values))
        self.what = what
        self.values = values


class CodeProblem(str):
    """What is wrong with a rack's codes, in English: what (`what`, a key of
    `CODE_PROBLEMS`) and the values it names, for the build to say it of its rack."""

    what: str
    values: dict[str, object]

    def __new__(cls, what: str, /, **values: object) -> "CodeProblem":
        problem = super().__new__(cls, CODE_PROBLEMS[what].format(**values))
        problem.what = what
        problem.values = values
        return problem


@dataclass(frozen=True, slots=True)
class Part:
    name: str
    spec: str = ""
    optional: bool = False


def parse_pattern(pattern: str) -> tuple[str | Part, ...]:
    """A code pattern as literal text and parts; `PatternError` says what is wrong."""
    if not pattern.strip():
        raise PatternError("patternEmpty")
    pieces: list[str | Part] = []
    at = 0
    for match in _PART.finditer(pattern):
        pieces.append(pattern[at : match.start()])
        name, spec = match["name"], match["spec"] or ""
        if name not in PARTS:
            raise PatternError("patternUnknownPart", part=name, parts=", ".join(PARTS))
        if not _SPEC.match(spec):
            raise PatternError("patternFormat", part=name, format=spec)
        pieces.append(Part(name, spec, match["optional"] == "?"))
        at = match.end()
    pieces.append(pattern[at:])
    literal = "".join(piece for piece in pieces if isinstance(piece, str))
    if "{" in literal or "}" in literal:
        raise PatternError("patternBrace")
    if not any(isinstance(piece, Part) for piece in pieces):
        raise PatternError("patternNoPart")
    return tuple(piece for piece in pieces if piece != "")


def parse_positions(
    value: object,
) -> tuple[dict[tuple[int, int, int, int], str], list[CodeProblem]]:
    """Codes set by hand: `bay/level/slot[/side]=code` items (a list, or one string with
    `;` or new lines between them); an empty code is a slot without a location."""
    if isinstance(value, str):
        items: Iterable[object] = re.split(r"[;\n]", value)
    elif isinstance(value, list | tuple):
        items = value
    else:
        return {}, [CodeProblem("codesNotList", value=value)]
    positions: dict[tuple[int, int, int, int], str] = {}
    problems: list[CodeProblem] = []
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
        match = _POSITION.match(item)
        code = match[5].strip() if match else ""
        if not match or len(code) > MAX_CODE or any(not c.isprintable() for c in code):
            problems.append(CodeProblem("codeNotSlot", item=item))
            continue
        bay, level, slot = int(match[1]), int(match[2]), int(match[3])
        positions[bay, level, slot, int(match[4] or 1)] = code
    return positions, problems


@dataclass(slots=True)
class CodeSettings:
    """How a rack's slots are numbered and named (ADR-0040)."""

    pattern: str
    aisle: str = ""
    aisle_b: str | None = None
    """Side B's aisle: the other side of a double-sided rack faces another aisle."""

    numbering: Numbering = "forward"
    first_column: int = 1
    column_step: int = 1
    """2, with a first column of 1 on one side of an aisle and 2 on the other: odd and even."""

    first_level: int = 1
    first_slot: int = 1
    positions: dict[tuple[int, int, int, int], str] = field(default_factory=dict)


def slot_index(structure: RackStructure, bay: int, level: int, slot: int, side: int) -> int:
    """Where a slot's code is in `structure.codes`; all counted from 0 from the run's start."""
    return ((side * structure.bays + bay) * len(structure.levels) + level) * structure.slots + slot


def location_codes(
    structure: RackStructure,
    settings: CodeSettings,
    rack: str,
    start: int = 0,
    total: int | None = None,
) -> tuple[tuple[str, ...], list[CodeProblem]]:
    """Every slot's code (in `slot_index` order) and what is wrong with them.

    A centre line's runs are one row: `start` bays come before this run, of `total`, and
    columns and the bays of codes set by hand count along the whole row.
    `PatternError` when the pattern cannot be read: the rack then has no codes.
    """
    pieces = parse_pattern(settings.pattern)
    bays, levels, slots, sides = (
        structure.bays,
        len(structure.levels),
        structure.slots,
        structure.sides,
    )
    total = total or bays
    counts = {"column": total, "bay": total, "level": levels, "slot": slots, "side": sides}
    codes: list[str] = []
    problems: list[CodeProblem] = []
    for side in range(sides):
        backwards = (settings.numbering == "reverse") != (
            settings.numbering == "serpentine" and side == 1
        )
        aisle = settings.aisle if side == 0 else (settings.aisle_b or settings.aisle)
        for bay in range(bays):
            column = total - start - 1 - bay if backwards else start + bay
            if settings.numbering == "serpentine" and side == 1:
                column += total
            for level in range(levels):
                for slot in range(slots):
                    values: dict[str, int | str] = {
                        "aisle": aisle,
                        "rack": rack,
                        "column": settings.first_column + settings.column_step * column,
                        "level": settings.first_level + level,
                        "slot": settings.first_slot + (slots - 1 - slot if backwards else slot),
                        "side": side + 1,
                    }
                    values["bay"] = values["column"]
                    codes.append(_code(pieces, values, counts))
    for (bay, level, slot, side), code in settings.positions.items():
        if not start < bay <= start + bays:
            continue  # another run's, or none's: the generator says so once
        if not (1 <= level <= levels and 1 <= slot <= slots and side <= sides):
            problems.append(
                CodeProblem("codeNoSlot", slot=f"{bay}/{level}/{slot}/{side}", code=code)
            )
            continue
        codes[slot_index(structure, bay - 1 - start, level - 1, slot - 1, side - 1)] = code
    for index, code in enumerate(codes):
        if len(code) > MAX_CODE:
            problems.append(CodeProblem("codeTooLong", code=code[:20], max=MAX_CODE))
            codes[index] = ""
    repeated = sorted(code for code, n in Counter(codes).items() if code and n > 1)
    if repeated:
        shown = ", ".join(repr(code) for code in repeated[:3])
        if len(repeated) > 3:
            problems.append(CodeProblem("codesSharedMore", codes=shown, more=len(repeated) - 3))
        else:
            problems.append(CodeProblem("codesShared", codes=shown))
    return tuple(codes), problems


def _code(
    pieces: Sequence[str | Part], values: dict[str, int | str], counts: dict[str, int]
) -> str:
    text: list[str] = []
    for piece in pieces:
        if isinstance(piece, str):
            text.append(piece)
            continue
        value = values[piece.name]
        if piece.optional and (counts.get(piece.name, 2) == 1 or value == ""):
            continue
        text.append(_format(value, piece.spec))
    return "".join(text)


def _format(value: int | str, spec: str) -> str:
    if spec in ("A", "a"):
        number = int(value) if isinstance(value, int) or value.isdigit() else None
        if number is None or number < 1:
            return str(value)
        letters = ""
        while number:
            number, rest = divmod(number - 1, 26)
            letters = chr(ord("A") + rest) + letters
        return letters if spec == "A" else letters.lower()
    if spec:
        width = int(spec)
        return (
            f"{value:0{width}d}"
            if isinstance(value, int) and value >= 0
            else str(value).zfill(width)
        )
    return str(value)
