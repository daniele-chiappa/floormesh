"""A floor's plan as an image: what an agent looks at to see what it made (ADR-0060).

Drawn from the scene's primitives in their order, with the plan's `+y` up, a scale bar
and, when the site knows it, an arrow to north. Stairs have their risers and an arrow up
from their foot, and the void they leave on the floor they reach the arrow's end; a ramp
has an arrow along its axis, a shaft a cross (ADR-0064). Elements asked for are drawn again on
top in a colour of their own. What is smaller than a pixel is a dot, so a plan of
hundreds of thousands of lines still shows where they lie.
"""

import functools
import math
from collections.abc import Collection, Mapping, Sequence
from io import BytesIO
from pathlib import Path
from typing import Final

from PIL import Image, ImageDraw, ImageFont

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.mapping.generators import number
from floormesh.mapping.primitives import (
    ExtrusionPrimitive,
    InstancesPrimitive,
    ModelPrimitive,
    OpeningPrimitive,
    PolygonPrimitive,
    PolylinePrimitive,
    Primitive,
)
from floormesh.mapping.query import Box, FloorIndex, opening_outline

MAX_SIZE: Final = 1600
"""Pixels of an image's longer side at most."""

FONTS: Final = (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),)
"""Fonts that write more than Latin-1 (the images' `fonts-dejavu-core`): dashes, quotes,
accents, Greek, Cyrillic. The first one found writes the texts; none, Pillow's own."""

MARGIN: Final = 24
BACKGROUND: Final = (255, 255, 255)
INK: Final = (60, 64, 72)
HIGHLIGHT: Final = (230, 0, 126)
"""The colour of the elements asked for: no style of FloorMesh's draws in it."""

LABELLED_KINDS: Final = frozenset({"zone", "floor", "room", "place"})
LABELS: Final = 60
"""Names written at most, the largest outlines first."""

type Rgb = tuple[int, int, int]


@functools.cache
def text_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """The font the plan's texts are written in."""
    for path in FONTS:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default(size=size)


class Rendering(ContractModel):
    width: int
    height: int
    box: Box
    """The part of the floor drawn, in site metres."""

    metres_per_pixel: float
    drawn: int
    highlighted: tuple[str, ...]
    missing: tuple[str, ...]
    """Ids asked for that the floor does not hold, or not inside the box."""


def render(
    index: FloorIndex,
    *,
    width: int = 1200,
    box: Box | None = None,
    highlight: Collection[str] = (),
    labels: bool = True,
) -> tuple[bytes, Rendering]:
    """The floor, or the part of it in `box`, `width` pixels wide at most (and at most
    `MAX_SIZE` high), as PNG."""
    bounds = index.scene.bounds
    view = box or (*bounds.min, *bounds.max)
    canvas = _Canvas(view, min(width, MAX_SIZE))
    seen = index.select(within=view)
    order = sorted(seen, key=lambda i: (index.primitives[i].draw_order, i))
    wanted = set(highlight)
    marked = [i for i in order if index.primitives[i].id in wanted]
    for i in order:
        b = index.boxes[i]
        if canvas.tiny(b):
            canvas.dot(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2), _stroke(index.primitives[i]))
        else:
            canvas.primitive(index.primitives[i])
    for i in marked:
        canvas.mark(index.primitives[i])
    if labels:
        canvas.labels(index, order, marked)
    canvas.scale_bar()
    if index.scene.north is not None:
        canvas.north(index.scene.north)
    found = {index.primitives[i].id for i in marked}
    return canvas.png(), Rendering(
        width=canvas.size[0],
        height=canvas.size[1],
        box=view,
        metres_per_pixel=round(1 / canvas.scale, 4),
        drawn=len(order),
        highlighted=tuple(sorted(found)),
        missing=tuple(sorted(wanted - found)),
    )


class _Canvas:
    def __init__(self, view: Box, width: int) -> None:
        min_x, min_y, max_x, max_y = view
        span_x, span_y = max(max_x - min_x, 1e-3), max(max_y - min_y, 1e-3)
        scale = (width - 2 * MARGIN) / span_x
        if span_y * scale + 2 * MARGIN > MAX_SIZE:
            scale = (MAX_SIZE - 2 * MARGIN) / span_y
        self.origin = (min_x, max_y)
        self.scale = scale
        self.size = (round(span_x * scale) + 2 * MARGIN, round(span_y * scale) + 2 * MARGIN)
        self.image = Image.new("RGB", self.size, BACKGROUND)
        self.draw = ImageDraw.Draw(self.image)
        self.font = text_font(12)

    def px(self, point: Sequence[float]) -> tuple[float, float]:
        return (
            MARGIN + (point[0] - self.origin[0]) * self.scale,
            MARGIN + (self.origin[1] - point[1]) * self.scale,
        )

    def tiny(self, box: Sequence[float]) -> bool:
        return (box[2] - box[0]) * self.scale < 0.8 and (box[3] - box[1]) * self.scale < 0.8

    def dot(self, point: Vec2, color: Rgb) -> None:
        self.draw.point(self.px(point), fill=color)

    def primitive(self, primitive: Primitive) -> None:
        style = primitive.style
        match primitive:
            case PolygonPrimitive() | ExtrusionPrimitive():
                fill = _rgb(style.fill, style.opacity)
                outline = _rgb(style.stroke) or (None if fill else INK)
                self.draw.polygon([self.px(p) for p in primitive.shape], fill=fill, outline=outline)
                if isinstance(primitive, PolygonPrimitive):
                    self.vertical(primitive)
            case PolylinePrimitive():
                points = [self.px(p) for p in primitive.points]
                if primitive.closed:
                    points.append(points[0])
                width = max(1, round(primitive.width * self.scale))
                self.draw.line(points, fill=_stroke(primitive), width=width)
            case OpeningPrimitive():
                ring = [self.px(p) for p in opening_outline(primitive)]
                self.draw.polygon(ring, fill=(250, 250, 250), outline=_stroke(primitive))
            case InstancesPrimitive() | ModelPrimitive():
                for point in _places(primitive):
                    self._disc(point, 2, _stroke(primitive))

    def vertical(self, primitive: PolygonPrimitive) -> None:
        """A stairs', a ramp's or a shaft's symbol, as plans have them (without the cut)."""
        said = primitive.properties
        kind = said.get("of") if primitive.kind == "void" else primitive.kind
        color = _stroke(primitive)
        if kind == "elevator":
            corners = [self.px(p) for p in primitive.shape[:4]]
            if len(corners) == 4:
                self.draw.line([corners[0], corners[2]], fill=color, width=1)
                self.draw.line([corners[1], corners[3]], fill=color, width=1)
            return
        axis = _points(said.get("axis"))
        if kind not in ("stairs", "ramp") or len(axis) < 2:
            return
        width = number(said.get("width"), 1.2) / 2
        if kind == "stairs" and primitive.kind == "stairs":
            flights = said.get("flights")
            for flight in flights if isinstance(flights, list) else []:
                ends = (
                    _points([flight.get("start"), flight.get("end")])
                    if isinstance(flight, dict)
                    else []
                )
                risers = int(number(flight.get("risers"), 0)) if isinstance(flight, dict) else 0
                if len(ends) == 2 and risers > 1:
                    self._risers(ends[0], ends[1], risers, width, color)
        if primitive.kind != "void":
            self._disc(axis[0], 2.5, color)
        self._arrow(axis, color)

    def _risers(self, start: Vec2, end: Vec2, risers: int, half: float, color: Rgb) -> None:
        """A flight's risers, across it, from its first one at `start` to its last at `end`."""
        dx, dy = end[0] - start[0], end[1] - start[1]
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return
        nx, ny = -dy / length * half, dx / length * half
        for k in range(risers):
            f = k / (risers - 1)
            x, y = start[0] + dx * f, start[1] + dy * f
            self.draw.line([self.px((x + nx, y + ny)), self.px((x - nx, y - ny))], fill=color)

    def _arrow(self, axis: Sequence[Vec2], color: Rgb) -> None:
        """A line along the axis, its head at the end: the way up."""
        points = [self.px(p) for p in axis]
        self.draw.line(points, fill=color, width=2)
        (x0, y0), (x1, y1) = points[-2], points[-1]
        length = math.hypot(x1 - x0, y1 - y0)
        if length < 1e-6:
            return
        ux, uy = (x1 - x0) / length, (y1 - y0) / length
        size = 8.0
        left = (x1 - ux * size - uy * size / 2, y1 - uy * size + ux * size / 2)
        right = (x1 - ux * size + uy * size / 2, y1 - uy * size - ux * size / 2)
        self.draw.polygon([(x1, y1), left, right], fill=color)

    def mark(self, primitive: Primitive) -> None:
        """Drawn again, over everything, in `HIGHLIGHT`."""
        match primitive:
            case PolygonPrimitive() | ExtrusionPrimitive():
                ring = [self.px(p) for p in primitive.shape]
                self.draw.polygon(ring, fill=_mix(HIGHLIGHT, 0.35), outline=HIGHLIGHT, width=3)
            case PolylinePrimitive():
                points = [self.px(p) for p in primitive.points]
                if primitive.closed:
                    points.append(points[0])
                width = max(3, round(primitive.width * self.scale))
                self.draw.line(points, fill=HIGHLIGHT, width=width)
            case OpeningPrimitive():
                outline = [self.px(p) for p in opening_outline(primitive)]
                self.draw.polygon(outline, fill=_mix(HIGHLIGHT, 0.35), outline=HIGHLIGHT, width=3)
            case InstancesPrimitive() | ModelPrimitive():
                for point in _places(primitive):
                    self._disc(point, 5, HIGHLIGHT)

    def labels(self, index: FloorIndex, order: Sequence[int], marked: Sequence[int]) -> None:
        """The ids of the elements asked for, above them, then the names of zones, rooms
        and floors in their middle (a room's number and name where it says, ADR-0062), the
        largest first: each where no other label is."""
        named = [
            i
            for i in order
            if index.primitives[i].kind in LABELLED_KINDS
            and _text(index.primitives[i].properties) is not None
        ]
        named.sort(key=lambda i: -_area(index.boxes[i].tolist()))
        taken: list[tuple[float, float, float, float]] = []
        for i in marked[:LABELS]:
            b = index.boxes[i]
            x, top = self.px(((b[0] + b[2]) / 2, b[3]))
            self._label((x, top - 3), index.primitives[i].id, HIGHLIGHT, "md", taken)
        for i in named[:LABELS]:
            b = index.boxes[i]
            properties = index.primitives[i].properties
            at = properties.get("label_at")
            spot = (
                (float(at[0]), float(at[1]))  # type: ignore[arg-type]
                if isinstance(at, list) and len(at) == 2
                else ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            )
            self._label(self.px(spot), str(_text(properties)), INK, "mm", taken)

    def _label(
        self,
        at: tuple[float, float],
        text: str,
        color: Rgb,
        anchor: str,
        taken: list[tuple[float, float, float, float]],
    ) -> None:
        box = self.draw.textbbox(at, text[:40], font=self.font, anchor=anchor, stroke_width=2)
        if any(_overlap(box, other) for other in taken):
            return
        taken.append(box)
        self.draw.text(
            at, text[:40], fill=color, font=self.font, anchor=anchor,
            stroke_width=2, stroke_fill=BACKGROUND,
        )  # fmt: skip

    def scale_bar(self) -> None:
        target = (self.size[0] - 2 * MARGIN) / 5 / self.scale
        length = _round_length(target)
        x0, y0 = MARGIN, self.size[1] - MARGIN / 2
        x1 = x0 + length * self.scale
        self.draw.line([(x0, y0), (x1, y0)], fill=INK, width=3)
        for x in (x0, x1):
            self.draw.line([(x, y0 - 5), (x, y0 + 1)], fill=INK, width=2)
        label = f"{length:g} m"
        self.draw.text((x1 + 6, y0), label, fill=INK, font=self.font, anchor="lm")

    def north(self, north: float) -> None:
        """An arrow to geographic north, `north` radians counter-clockwise from `+y`."""
        cx, cy, r = self.size[0] - MARGIN - 14, MARGIN + 18, 14
        dx, dy = -math.sin(north), -math.cos(north)  # on the image, y points down
        tip = (cx + dx * r, cy + dy * r)
        left = (cx - dy * r * 0.4 - dx * r * 0.6, cy + dx * r * 0.4 - dy * r * 0.6)
        right = (cx + dy * r * 0.4 - dx * r * 0.6, cy - dx * r * 0.4 - dy * r * 0.6)
        self.draw.polygon([tip, left, (cx, cy), right], fill=INK)
        label = (cx + dx * (r + 9), cy + dy * (r + 9))
        self.draw.text(label, "N", fill=INK, font=self.font, anchor="mm")

    def png(self) -> bytes:
        data = BytesIO()
        self.image.save(data, format="PNG", optimize=True)
        return data.getvalue()

    def _disc(self, point: Vec2, radius: float, color: Rgb) -> None:
        x, y = self.px(point)
        self.draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)


def _text(properties: Mapping[str, object]) -> str | None:
    """What an area is labelled with: its `label` (a room's), else its `name`."""
    for key in ("label", "name"):
        if isinstance(value := properties.get(key), str) and value:
            return value
    return None


def _points(value: object) -> list[Vec2]:
    """Points `[x, y]` from a primitive's properties; nothing if one is not a point."""
    if not isinstance(value, list):
        return []
    found = []
    for p in value:
        if not (
            isinstance(p, list) and len(p) >= 2 and all(isinstance(v, int | float) for v in p[:2])
        ):
            return []
        found.append((float(p[0]), float(p[1])))
    return found


def _places(primitive: InstancesPrimitive | ModelPrimitive) -> list[Vec2]:
    transforms = (
        primitive.transforms
        if isinstance(primitive, InstancesPrimitive)
        else (primitive.transform,)
    )
    return [(t.translation[0], t.translation[1]) for t in transforms]


def _overlap(a: Sequence[float], b: Sequence[float]) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _area(box: Sequence[float]) -> float:
    return float((box[2] - box[0]) * (box[3] - box[1]))


def _round_length(metres: float) -> float:
    """1, 2 or 5 times a power of ten, at most `metres`."""
    power = math.pow(10, math.floor(math.log10(max(metres, 1e-6))))
    for step in (5, 2, 1):
        if step * power <= metres:
            return step * power
    return power


def _mix(color: Rgb, opacity: float) -> Rgb:
    r, g, b = color
    return (
        round(r * opacity + BACKGROUND[0] * (1 - opacity)),
        round(g * opacity + BACKGROUND[1] * (1 - opacity)),
        round(b * opacity + BACKGROUND[2] * (1 - opacity)),
    )


def _rgb(color: str | None, opacity: float = 1.0) -> Rgb | None:
    """A style's `#rgb` or `#rrggbb` on white, as seen through `opacity`."""
    if not color or not color.startswith("#") or len(color) not in (4, 7):
        return None
    digits = color[1:] if len(color) == 7 else "".join(c * 2 for c in color[1:])
    try:
        rgb = (int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))
    except ValueError:
        return None
    return _mix(rgb, opacity)


def _stroke(primitive: Primitive) -> Rgb:
    return _rgb(primitive.style.stroke) or _rgb(primitive.style.fill) or INK
