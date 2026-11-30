"""Generate maps/a1-structure.dxf, the structural drawing of the demo plant.

Run from the repository root:

    docker compose run --rm tools bash -c \
        'cd backend && uv run python ../examples/sites/demo-plant/tools/generate_structure.py'

The hall is 60 m x 30 m, drawn in millimetres like most CAD plans. Layers follow
the demo site's layer rules: A-WALL, A-COLS (columns as block references),
RACKS, FLOOR and ZONE-STORAGE (a hatch; DXF layer names cannot contain ":").
"""

from pathlib import Path

import ezdxf
from ezdxf import units

OUT = Path(__file__).resolve().parents[1] / "maps" / "a1-structure.dxf"
M = 1000  # millimetres per metre


def main() -> None:
    doc = ezdxf.new("R2018", setup=False)
    doc.units = units.MM
    doc.header["$TDCREATE"] = doc.header["$TDUPDATE"] = 2461309.0  # fixed date: stable output
    for name in ("A-WALL", "A-COLS", "RACKS", "FLOOR", "ZONE-STORAGE", "A-ANNO"):
        doc.layers.add(name)
    msp = doc.modelspace()

    # Outer walls as centre lines, with a loading-dock door (south) and a
    # personnel door (west); an office partition in the north-west corner.
    walls = [
        ((0, 0), (44, 0)),
        ((48, 0), (60, 0)),
        ((60, 0), (60, 30)),
        ((60, 30), (0, 30)),
        ((0, 30), (0, 16)),
        ((0, 12), (0, 0)),
        ((0, 25), (10, 25)),
        ((11, 25), (12, 25)),
        ((12, 25), (12, 30)),
    ]
    for start, end in walls:
        msp.add_line(_mm(start), _mm(end), dxfattribs={"layer": "A-WALL"})

    # Columns: a 400 mm square block drawn on layer 0, inserted on A-COLS, so the
    # importer must expand blocks and let layer-0 entities inherit the layer.
    column = doc.blocks.new("COLUMN")
    column.add_lwpolyline(
        [(-200, -200), (200, -200), (200, 200), (-200, 200)], close=True, dxfattribs={"layer": "0"}
    )
    for x in (20, 40):
        for y in (0.2, 29.8):
            msp.add_blockref("COLUMN", _mm((x, y)), dxfattribs={"layer": "A-COLS"})

    # Eight rack rows inside the AGV loop, with a cross aisle between x 30 and 34.
    for y in (9.0, 12.5, 16.0, 19.5):
        for x0, x1 in ((12, 30), (34, 48)):
            msp.add_lwpolyline(
                [_mm((x0, y)), _mm((x1, y)), _mm((x1, y + 1.1)), _mm((x0, y + 1.1))],
                close=True,
                dxfattribs={"layer": "RACKS"},
            )

    msp.add_lwpolyline(
        [_mm((0, 0)), _mm((60, 0)), _mm((60, 30)), _mm((0, 30))],
        close=True,
        dxfattribs={"layer": "FLOOR"},
    )

    storage = msp.add_hatch(color=3, dxfattribs={"layer": "ZONE-STORAGE"})
    storage.paths.add_polyline_path(
        [_mm((44, 1)), _mm((58, 1)), _mm((58, 4)), _mm((44, 4))], is_closed=True
    )

    msp.add_text("DEMO PLANT - A1", dxfattribs={"layer": "A-ANNO", "height": 500}).set_placement(
        _mm((1, 28))
    )
    doc.saveas(OUT)
    print(f"wrote {OUT}")


def _mm(point: tuple[float, float]) -> tuple[float, float]:
    return point[0] * M, point[1] * M


if __name__ == "__main__":
    main()
