"""Write the demo's production hall, floor P1 (`production/maps/p1-sketch.geojson`).

An 80 m by 40 m hall with a yard to the east: a services corridor along the
south wall (the toilet, a privacy zone; the coffee machine; the break area; the
entrance), and two departments, Assembly and Machining, each with two work
centres and their workbenches, a time clock at its door and a siren. Walkways
cover where people walk; the muster point is in the yard. Run it from the
repository root (in the tools container) after changing the layout:

    docker compose run --rm tools python examples/sites/demo-plant/tools/generate_production.py
"""

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "production" / "maps" / "p1-sketch.geojson"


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


def wall(wall_id: str, *points: tuple[float, float], height: float = 6.0) -> dict[str, Any]:
    return line(*points, layer="walls", generator="wall", id=wall_id, height=height, thickness=0.3)


def door(door_id: str, a: tuple[float, float], b: tuple[float, float], kind: str = "door") -> Any:
    return line(a, b, layer="openings", generator=kind, id=door_id, height=2.4)


def zone(zone_id: str, rings: Any, zone_type: str, **properties: Any) -> dict[str, Any]:
    return polygon(rings, layer=f"zone:{zone_type}", generator="zone", id=zone_id,
                   type=zone_type, **properties)  # fmt: skip


BENCHES = {
    "cell-a1": [("wb-a1", 6), ("wb-a2", 11), ("wb-a3", 16)],
    "cell-a2": [("wb-a4", 26), ("wb-a5", 33)],
    "cell-m1": [("wb-m1", 46), ("wb-m2", 51), ("wb-m3", 56)],
    "cell-m2": [("wb-m4", 66), ("wb-m5", 73)],
}
BENCH_Y = 32.0


def build() -> dict[str, Any]:
    features = [
        polygon(
            [[[0, 0], [90, 0], [90, 22], [80, 22], [80, 40], [0, 40], [0, 0]]],
            layer="floor",
            generator="floor",
            id="p1-floor",
        ),
        # The hall, with the entrance (south), the yard door (east), an emergency exit (north).
        wall("w-south", (0, 0), (80, 0)),
        wall("w-east-yard", (80, 0), (80, 22)),
        wall("w-east", (80, 22), (80, 40)),
        wall("w-north", (80, 40), (0, 40)),
        wall("w-west", (0, 40), (0, 0)),
        door("entrance", (39, 0), (41, 0)),
        door("yard-door", (80, 4), (80, 6)),
        door("exit-north", (70, 40), (72, 40)),
        # Services along the south wall, and the toilet's room.
        wall("w-services", (6, 10), (80, 10), height=3.5),
        wall("w-toilet", (6, 0), (6, 10), height=3.5),
        wall("w-toilet-north", (0, 10), (6, 10), height=3.5),
        door("toilet-door", (6, 4.4), (6, 5.4)),
        door("assembly-door", (19, 10), (21, 10)),
        door("main-door", (39, 10), (41, 10)),
        door("machining-door", (59, 10), (61, 10)),
        # Between the departments.
        wall("w-departments", (40, 10), (40, 40)),
        door("between-door", (40, 24), (40, 26)),
        # Machining's material racks, between its aisle and its cells.
        polygon(box(44, 17, 58, 18), layer="racks", generator="rack", id="rack-m1", levels=3),
        polygon(box(62, 17, 76, 18), layer="racks", generator="rack", id="rack-m2", levels=3),
        # Where people walk (ADR-0028), and where they walk to.
        zone("walk-services", box(6.4, 0.4, 79.6, 9.6), "walkway", name="Services corridor"),
        zone("walk-assembly", box(0.4, 10.4, 39.6, 39.6), "walkway", name="Assembly floor"),
        zone("walk-machining", box(40.4, 10.4, 79.6, 39.6), "walkway", name="Machining floor"),
        zone("walk-yard", box(80.4, 0.4, 89.6, 21.6), "walkway", name="Yard"),
        zone(
            "toilet",
            box(0.4, 0.4, 5.6, 9.6),
            "amenity",
            amenity="toilet",
            name="Toilet",
            people="hidden",
        ),
        zone("coffee", box(30, 1, 34, 4), "amenity", amenity="coffee", name="Coffee"),
        zone("break-area", box(44, 1, 56, 6), "amenity", amenity="break_area", name="Break area"),
        zone("exit-south", box(38.5, 0.4, 41.5, 1.6), "amenity", amenity="exit", name="Entrance"),
        zone(
            "exit-north-zone",
            box(69, 38.4, 73, 39.6),
            "amenity",
            amenity="exit",
            name="Emergency exit",
        ),
        zone("muster", box(83, 8, 88, 18), "amenity", amenity="muster_point", name="Muster point"),
        # Places (ADR-0025): the departments and their work centres.
        zone("assembly", box(0, 10, 40, 40), "area", name="Assembly", level="department"),
        zone("machining", box(40, 10, 80, 40), "area", name="Machining", level="department"),
        zone("cell-a1", box(2, 26, 19, 38), "area", name="Cell A1", level="work_centre"),
        zone("cell-a2", box(21, 26, 38, 38), "area", name="Cell A2", level="work_centre"),
        zone("cell-m1", box(42, 26, 59, 38), "area", name="Cell M1", level="work_centre"),
        zone("cell-m2", box(61, 26, 78, 38), "area", name="Cell M2", level="work_centre"),
        # The time clocks at the departments' doors, fed by their readers.
        point(
            20,
            11.2,
            layer="fixtures",
            generator="fixture",
            widget="time-clock",
            id="tc-asm",
            sources="reader:TCR-ASM",
        ),
        point(
            60,
            11.2,
            layer="fixtures",
            generator="fixture",
            widget="time-clock",
            id="tc-mac",
            sources="reader:TCR-MAC",
        ),
    ]
    for benches in BENCHES.values():
        for bench_id, x in benches:
            code = bench_id.removeprefix("wb-").upper()
            features.append(
                point(
                    x,
                    BENCH_Y,
                    layer="fixtures",
                    generator="fixture",
                    widget="workbench",
                    id=bench_id,
                    sources=f"counter:CNT-{code}, terminal:TRM-{code}, badge:BDG-{code}",
                )
            )
    return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")
