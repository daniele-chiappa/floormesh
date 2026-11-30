"""Write the demo's warehouse, floor W1 (`warehouse/maps/w1-sketch.geojson`).

A 62 m by 52 m hall of pallet racks (ADR-0040): ten double-sided rows, north to south,
each ten bays of 2.7 m, six levels and two pallets a bay on each side, so 2,400 storage
locations. Eleven aisles run between and beside them; an aisle's west face is its side
A, its east face its side B, and a location's code says its aisle and side, column (from
the south), level (a letter, from the floor) and slot: `05A-07-B1`. The docks are along
the south wall, with their staging bays drawn by hand (`DOCK-1`…, `STAGE-01`…); the AGVs
charge along the north wall. Run it from the repository root (in the tools container)
after changing the layout:

    docker compose run --rm tools python examples/sites/demo-plant/tools/generate_warehouse.py
"""

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "warehouse" / "maps" / "w1-sketch.geojson"

WIDTH, DEPTH = 62.0, 52.0
ROWS = 10
FIRST_ROW_X = 6.0
ROW_PITCH = 5.6
"""Between two rows' centre lines: a 2.2 m deep rack and a 3.4 m aisle."""

RACK_SOUTH, BAYS, BAY_WIDTH = 12.0, 10, 2.7
LEVEL_HEIGHTS = "1.6 1.5 1.5 1.5 1.5 1.5"
CODE_PATTERN = "{aisle:02}{side:A}-{column:02}-{level:A}{slot}"


def feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def box(x0: float, y0: float, x1: float, y1: float) -> list[list[list[float]]]:
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]


def polygon(rings: Any, **properties: Any) -> dict[str, Any]:
    return feature({"type": "Polygon", "coordinates": rings}, **properties)


def line(*points: tuple[float, float], **properties: Any) -> dict[str, Any]:
    return feature({"type": "LineString", "coordinates": [list(p) for p in points]}, **properties)


def point(x: float, y: float, **properties: Any) -> dict[str, Any]:
    return feature({"type": "Point", "coordinates": [x, y]}, **properties)


def wall(wall_id: str, *points: tuple[float, float]) -> dict[str, Any]:
    return line(*points, layer="walls", generator="wall", id=wall_id, height=11.0, thickness=0.3)


def door(door_id: str, a: tuple[float, float], b: tuple[float, float]) -> dict[str, Any]:
    return line(a, b, layer="openings", generator="sectional-door", id=door_id)


def rack(row: int) -> dict[str, Any]:
    """Row `row` (from 1, west to east), drawn south to north: its first side (A) faces
    east, the next aisle's west face; its second side (B) faces west, its own aisle's
    east face. Aisle `row` is west of it, aisle `row + 1` east."""
    x = FIRST_ROW_X + (row - 1) * ROW_PITCH
    return line(
        (x, RACK_SOUTH),
        (x, RACK_SOUTH + BAYS * BAY_WIDTH),
        layer="racks",
        generator="rack",
        id=f"row-{row:02}",
        type="pallet",
        bay_width=BAY_WIDTH,
        slots_per_bay=2,
        double_sided=True,
        depth=2.2,
        level_heights=LEVEL_HEIGHTS,
        code_pattern=CODE_PATTERN,
        aisle=str(row + 1),
        aisle_b=str(row),
    )


def floor_location(code: str, x: float, y: float, size: float) -> dict[str, Any]:
    return point(x, y, layer="locations", generator="location", id=code.lower(), code=code,
                 size=size)  # fmt: skip


def zone(zone_id: str, rings: Any, zone_type: str, **properties: Any) -> dict[str, Any]:
    return polygon(rings, layer=f"zone:{zone_type}", generator="zone", id=zone_id,
                   type=zone_type, **properties)  # fmt: skip


def build() -> dict[str, Any]:
    features = [
        polygon(box(0, 0, WIDTH, DEPTH), layer="floor", generator="floor", id="w1-floor"),
        wall("w-south", (0, 0), (WIDTH, 0)),
        wall("w-east", (WIDTH, 0), (WIDTH, DEPTH)),
        wall("w-north", (WIDTH, DEPTH), (0, DEPTH)),
        wall("w-west", (0, DEPTH), (0, 0)),
        *(door(f"dock-door-{n + 1}", (8 + 12 * n, 0), (12 + 12 * n, 0)) for n in range(4)),
        *(rack(row) for row in range(1, ROWS + 1)),
        # The docks' bays and the staging lanes before the racks, on the floor.
        *(floor_location(f"DOCK-{n + 1}", 10 + 12 * n, 3, 3.0) for n in range(4)),
        *(floor_location(f"STAGE-{n + 1:02}", 7 + 6.5 * n, 8, 2.0) for n in range(8)),
        # Places (ADR-0025): the warehouse, its docks and its racks.
        zone("warehouse", box(0, 0, WIDTH, DEPTH), "area", name="Warehouse", level="warehouse"),
        zone("docks", box(0.4, 0.4, WIDTH - 0.4, 10.5), "area", name="Docks", level="area"),
        zone("racking", box(0.4, 10.5, WIDTH - 0.4, 41), "area", name="Racking", level="area"),
        zone("charging", box(4, 46, 30, 51.4), "charging", name="AGV charging"),
    ]
    return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
