"""A floor's plan as an image: its size, its scale bar, its arrow to north."""

import io

import numpy as np
import pytest
from PIL import Image, ImageFont

from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.query import FloorIndex
from floormesh.mapping.render import (
    INK,
    MAX_SIZE,
    _Canvas,
    _round_length,
    render,
    text_font,
)
from floormesh.mapping.scene import Bounds, FloorInfo, FloorScene
from tests.mapping.test_query import square
from tests.mapping.test_verticals import THREE, shaft, stairs, three_floors


def plan(width: float, height: float, north: float | None = None) -> FloorIndex:
    scene = FloorScene(
        site="s", floor=FloorInfo(id="A1"), bounds=Bounds(min=(0, 0), max=(width, height)),
        north=north, primitives=(square("hall", 0, 0, min(width, height), kind="floor"),),
    )  # fmt: skip
    return FloorIndex(scene)


def pixels(png: bytes) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))


def test_scale_bars_are_round() -> None:
    assert [_round_length(m) for m in (0.7, 3.2, 19.9, 20.0, 470.0)] == [0.5, 2, 10, 20, 200]


def test_a_tall_plan_keeps_within_the_largest_size() -> None:
    png, info = render(plan(10, 400), width=1200)
    assert info.height <= MAX_SIZE
    assert info.width < 200  # its width scaled as its height
    assert pixels(png).shape[:2] == (info.height, info.width)


def test_north_is_drawn_only_when_known() -> None:
    def corner(index: FloorIndex) -> int:
        image = pixels(render(index, width=600, labels=False)[0])
        return int((image[:60, -60:] == INK).all(axis=2).sum())  # the top right corner

    assert corner(plan(100, 50)) == 0
    assert corner(plan(100, 50, north=0.4)) > 20


def test_a_room_is_labelled_with_its_number_and_name_where_it_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    written: list[tuple[str, tuple[float, float]]] = []
    monkeypatch.setattr(
        _Canvas, "_label", lambda self, at, text, color, anchor, taken: written.append((text, at))
    )
    scene = FloorScene(
        site="s", floor=FloorInfo(id="A1"), bounds=Bounds(min=(0, 0), max=(100, 100)),
        primitives=(
            square("room-1-01", 0, 0, 40, type="room", label="1.01 Offices", label_at=[10, 30]),
            square("assembly", 50, 50, 40, name="Assembly"),
        ),
    )  # fmt: skip
    render(FloorIndex(scene), width=1000)

    assert [text for text, _ in written] == ["1.01 Offices", "Assembly"]
    canvas = _Canvas((0, 0, 100, 100), 1000)
    assert written == [("1.01 Offices", canvas.px((10, 30))), ("Assembly", canvas.px((70, 70)))]


def test_stairs_have_their_risers_and_arrow_and_a_shaft_its_cross(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built = SitePipeline().build(THREE, three_floors(stairs(), shaft(to="F2")))
    risers: list[tuple[int, str]] = []
    arrows: list[tuple[str, list[tuple[float, float]]]] = []
    floor = ""
    monkeypatch.setattr(
        _Canvas, "_risers", lambda self, start, end, n, half, color: risers.append((n, floor))
    )
    real_arrow = _Canvas._arrow

    def arrow(self: _Canvas, axis: list[tuple[float, float]], color: tuple[int, int, int]) -> None:
        arrows.append((floor, list(axis)))
        real_arrow(self, axis, color)

    monkeypatch.setattr(_Canvas, "_arrow", arrow)
    images = {}
    for floor in ("F0", "F1"):
        images[floor] = render(FloorIndex(built.floors[floor].scene), width=800, labels=False)

    # On the floor they start from, their 20 risers and the arrow up from their foot; on the
    # floor they reach, the arrow's end over their void, the same way.
    assert risers == [(20, "F0")]
    assert [(f, axis[0], axis[-1]) for f, axis in arrows] == [
        ("F0", (2.0, 2.0), (7.32, 2.0)),
        ("F1", (2.0, 2.0), (7.32, 2.0)),
    ]
    png, info = images["F0"]
    middle = _Canvas(info.box, info.width).px((16, 9))  # the shaft's, where its cross meets
    x, y = round(middle[0]), round(middle[1])
    around = pixels(png)[y - 1 : y + 2, x - 1 : x + 2].reshape(-1, 3)
    assert (around == (0x5D, 0x67, 0x73)).all(axis=1).any()


def test_texts_beyond_latin_1_are_written_not_boxed() -> None:
    """The name "Hall A \u2013 Storage" was written with a box for its dash."""
    font = text_font(12)
    assert isinstance(font, ImageFont.FreeTypeFont)
    assert font.getname()[0] == "DejaVu Sans"  # the images' fonts-dejavu-core
    missing = bytes(font.getmask("\U000f0000"))  # a private code point: no glyph
    # Dashes, quotes, guillemets, an accent, degrees, a square, the euro, Greek, Cyrillic.
    for text in "\u2013\u2014\u201c\u201d\u00ab\u00bb\u00e9\u00b0\u00b2\u20ac\u03a9\u0436":
        assert bytes(font.getmask(text)) != missing, text
