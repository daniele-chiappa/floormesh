"""The texts of a CAD drawing (iteration 17): the names of its rooms and halls, the letter
of its north arrow, the labels of its racks, for an agent tracing it (MCP's
`drawing_texts`). Builds leave texts out; this reads them on their own: TEXT and MTEXT of
the model space, the attributes of its block references (a room's tag is often one), and
what blocks holding texts write, where each reference places it. Positions are in the
site's metres when a source of the draft places the drawing, else in its own units.
"""

from collections.abc import Iterable, Iterator
from typing import Final, Literal

from ezdxf.document import Drawing
from ezdxf.entities.dxfgfx import DXFGraphic
from ezdxf.entities.insert import Insert
from ezdxf.entities.mtext import MText
from ezdxf.entities.text import Text
from ezdxf.math import Vec3
from pydantic import Field

from floormesh.core.geometry import Vec2
from floormesh.core.model import ContractModel
from floormesh.mapping.importers.dwg import convert_to_dxf
from floormesh.mapping.importers.dxf import (
    INSUNITS_TO_METERS,
    MAX_BLOCK_DEPTH,
    read_drawing,
    rule_name,
)
from floormesh.mapping.manifest import UNIT_TO_METERS, SourceSpec
from floormesh.mapping.shapes import Affine2D

TEXTS_REVISION: Final = 1
"""Bump when `read_texts` tells something else of the same file: kept answers are left."""

type TextKind = Literal["text", "mtext", "attribute"]


class DrawingText(ContractModel):
    text: str
    """As shown: MTEXT's formatting codes and TEXT's special characters made plain."""

    layer: str
    kind: TextKind
    position: Vec2
    """Its insertion point."""

    height: float = Field(ge=0)
    rotation: float = 0.0
    """Degrees counter-clockwise, as placed."""

    block: str | None = None
    """The block whose reference writes it (an attribute, a text inside a block)."""


class DrawingTexts(ContractModel):
    file: str
    placed: bool
    """Positions and heights in the site's metres, as a source of the draft places the
    drawing; else in the drawing's own coordinates and units."""

    texts: tuple[DrawingText, ...] = ()


def read_texts(data: bytes, path: str, source: SourceSpec | None) -> DrawingTexts:
    """The texts of a DXF or DWG file, placed as `source` places it when given. CPU-bound:
    a job (`floormesh.mapping.jobs`)."""
    if path.lower().endswith(".dwg"):
        data, _ = convert_to_dxf(data, path)
    doc, _ = read_drawing(data, path)
    place, scale = _placing(doc, source)
    turned = source.rotation if source is not None else 0.0
    texts = [
        DrawingText(
            text=text,
            layer=layer,
            kind=kind,
            position=place.point(where.x, where.y),
            height=round(height * scale, 6),
            rotation=round((rotation + turned) % 360, 6),
            block=block,
        )
        for text, layer, kind, where, height, rotation, block in _texts(doc)
        if text.strip()
    ]
    return DrawingTexts(file=path, placed=source is not None, texts=tuple(texts))


def _placing(doc: Drawing, source: SourceSpec | None) -> tuple[Affine2D, float]:
    """As the importer places the drawing (units, rotation, offset), and its scale; as it
    is without a source."""
    if source is None:
        return Affine2D(), 1.0
    if source.units is not None:
        scale = UNIT_TO_METERS[source.units]
    else:
        scale = INSUNITS_TO_METERS.get(int(doc.header.get("$INSUNITS", 0)), 1.0)
    place = Affine2D.from_parts(scale=scale, rotation_deg=source.rotation, offset=source.offset)
    return place, scale


type _Found = tuple[str, str, TextKind, Vec3, float, float, str | None]


def _texts(doc: Drawing) -> Iterator[_Found]:
    holding = _Holding(doc)
    yield from _walk(doc.modelspace(), None, None, 0, holding)


class _Holding:
    """Whether a block writes texts, itself or through the blocks it places: asked once."""

    def __init__(self, doc: Drawing) -> None:
        self._doc = doc
        self._known: dict[str, bool] = {}

    def texts(self, name: str, depth: int = 0) -> bool:
        if name not in self._known:
            self._known[name] = False  # a block placing itself writes nothing more
            block = self._doc.blocks.get(name)
            self._known[name] = block is not None and any(
                isinstance(e, Text | MText)
                or (
                    isinstance(e, Insert)
                    and depth < MAX_BLOCK_DEPTH
                    and self.texts(str(e.dxf.name), depth + 1)
                )
                for e in block
            )
        return self._known[name]


def _walk(
    entities: Iterable[DXFGraphic],
    parent_layer: str | None,
    block: str | None,
    depth: int,
    holding: _Holding,
) -> Iterator[_Found]:
    for entity in entities:
        layer = str(entity.dxf.get("layer", "0"))
        if layer == "0" and parent_layer is not None:
            layer = parent_layer
        if isinstance(entity, Text):  # ATTRIB is a TEXT too
            kind: TextKind = "attribute" if entity.dxftype() == "ATTRIB" else "text"
            yield (
                entity.plain_text(), layer, kind, entity.ocs().to_wcs(entity.dxf.insert),
                float(entity.dxf.get("height", 0.0)), float(entity.dxf.get("rotation", 0.0)),
                block,
            )  # fmt: skip
        elif isinstance(entity, MText):
            yield (
                str(entity.plain_text()), layer, "mtext", Vec3(entity.dxf.insert),
                float(entity.dxf.get("char_height", 0.0)), entity.get_rotation(), block,
            )  # fmt: skip
        elif isinstance(entity, Insert):
            name = rule_name(entity.doc, str(entity.dxf.name)) if entity.doc else entity.dxf.name
            for copy in entity.multi_insert() if entity.mcount > 1 else (entity,):
                yield from _walk(copy.attribs, layer, str(name), depth, holding)
                if depth < MAX_BLOCK_DEPTH and holding.texts(str(copy.dxf.name)):
                    yield from _walk(_drawn(copy), layer, str(name), depth + 1, holding)


def _drawn(insert: Insert) -> list[DXFGraphic]:
    """What a reference's block draws, where it places it; nothing of one that cannot be
    read: the rest of the drawing is read all the same."""
    try:
        return list(insert.virtual_entities())
    except Exception:
        return []
