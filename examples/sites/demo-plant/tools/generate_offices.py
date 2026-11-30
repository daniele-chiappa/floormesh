"""Write the demo's office building, floors O0 and O1, and the street below its grounds,
floor OS (`offices/maps/o0-sketch.geojson`, `o1-sketch.geojson`, `os-sketch.geojson`;
iterations 20 and 21).

A building of 20 m by 12 m on two floors, drawn by its walls (ADR-0062), in grounds with
a muster point. On the ground floor, the lobby with the entrance and the reception, two
offices and a toilet; on the first floor, two offices, a toilet and the canteen. U-shaped
stairs and an elevator join them (ADR-0064), from the stair hall at the lobby's back to
the canteen. The grounds stand 0.5 m above the street, where vehicles have a dock: a ramp
goes up from it to the grounds in front of the entrance (ADR-0066). Its simulated crews
and elevator are in ../connectors.yaml (sim-off0, sim-off1), its delivery robot is an AMR
of ../emulators/vda5050.yaml; its view is ../views/offices.yaml. Run it from the
repository root (in the tools container) after changing the layout:

    docker compose run --rm tools python examples/sites/demo-plant/tools/generate_offices.py
"""

import json
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "offices" / "maps"

OUTLINE = [[10, 8], [30, 8], [30, 20], [10, 20], [10, 8]]
"""The building, its outer walls inside it: their inner faces 0.3 m in."""

STAIRS = [[25.7, 17.725], [29.075, 17.725], [29.075, 19.075], [25.7, 19.075]]
"""The stairs' walking line: two flights of 1.25 m side by side, 0.1 m apart, in the stair
hall's corner (5.5 by 2.6 m from x 25.7, y 17.1), a landing at the east wall."""

SHAFT = [[21.8, 17.7], [23.8, 17.7], [23.8, 19.7], [21.8, 19.7], [21.8, 17.7]]
"""The elevator's shaft, its door on its first side (south), onto the stair hall."""

RAMP = [[24, -11.8], [24, 0.2]]
"""The entrance ramp's line (iteration 21): from the street up 0.5 m to the grounds, 12 m at
4.2 %, 1.5 m wide on its axis, its top at the grounds' edge in line with the entrance. As
gentle as a delivery robot climbs (5 %) and a wheelchair (8 %)."""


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


def partition(wall_id: str, a: tuple[float, float], b: tuple[float, float]) -> dict[str, Any]:
    return line(a, b, layer="walls", generator="wall", id=wall_id, building="offices",
                thickness=0.1, join=True, to_storey=True)  # fmt: skip


def opening(opening_id: str, a: tuple[float, float], b: tuple[float, float], kind: str) -> Any:
    return line(a, b, layer="openings", generator=kind, id=opening_id)


def zone(zone_id: str, rings: Any, zone_type: str, **properties: Any) -> dict[str, Any]:
    return polygon(rings, layer=f"zone:{zone_type}", generator="zone", id=zone_id,
                   type=zone_type, **properties)  # fmt: skip


def room(room_id: str, rings: Any, number: str, name: str, use: str) -> dict[str, Any]:
    return polygon(rings, layer="rooms", generator="zone", id=room_id, type="room",
                   building="offices", number=number, name=name, use=use)  # fmt: skip


def desk(desk_id: str, x: float, y: float) -> dict[str, Any]:
    code = "D" + desk_id.removeprefix("desk-").upper()  # CNT-DA1: not the hall's CNT-A1
    return point(x, y, layer="fixtures", generator="fixture", widget="workbench", id=desk_id,
                 sources=f"counter:CNT-{code}, terminal:TRM-{code}")  # fmt: skip


def clock(clock_id: str, x: float, y: float, reader: str) -> dict[str, Any]:
    return point(x, y, layer="fixtures", generator="fixture", widget="time-clock", id=clock_id,
                 sources=f"reader:{reader}")  # fmt: skip


def building(floor: str) -> list[dict[str, Any]]:
    """The building on a floor: its outline and outer walls, up to the floor above."""
    return [
        polygon([OUTLINE], layer="buildings", generator="building", id="offices",
                name="Offices", number="1"),
        polygon([OUTLINE], layer="walls", generator="wall", id=f"{floor}-outer",
                building="offices", thickness=0.3, side="inside", to_storey=True),
    ]  # fmt: skip


def ground() -> dict[str, Any]:
    """O0: the grounds and the muster point, the lobby, two offices and a toilet; the stairs
    and the elevator start here."""
    features = [
        polygon(box(0, 0, 40, 28), layer="floor", generator="floor", id="o0-grounds",
                use="courtyard"),
        *building("o0"),
        partition("o0-w-offices", (10.3, 11), (21, 11)),
        partition("o0-w-ab", (17, 11), (17, 19.7)),
        partition("o0-w-hall", (21, 11), (21, 19.7)),
        partition("o0-w-toilet", (13, 8.3), (13, 11)),
        opening("o0-entrance", (23, 8.15), (24.8, 8.15), "door"),
        opening("o0-toilet-door", (13, 9.2), (13, 10.2), "door"),
        opening("o0-office-a-door", (14, 11), (15, 11), "door"),
        opening("o0-office-b-door", (18.5, 11), (19.5, 11), "door"),
        opening("o0-win-a1", (12, 19.85), (14, 19.85), "window"),
        opening("o0-win-a2", (10.15, 15), (10.15, 17), "window"),
        opening("o0-win-b", (18.2, 19.85), (19.8, 19.85), "window"),
        opening("o0-win-lobby", (26, 8.15), (28.5, 8.15), "window"),
        room("o0-office-a", box(10.3, 11.05, 16.95, 19.7), "0.01", "Office A", "office"),
        room("o0-office-b", box(17.05, 11.05, 20.95, 19.7), "0.02", "Office B", "office"),
        room("o0-toilet-room", box(10.3, 8.3, 12.95, 10.95), "0.03", "Toilet", "toilet"),
        room(
            "o0-lobby",
            [[[13.05, 8.3], [29.7, 8.3], [29.7, 19.7], [21.05, 19.7], [21.05, 11.05],
              [13.05, 11.05], [13.05, 8.3]]],
            "0.04", "Lobby", "lobby",
        ),
        line(*STAIRS, layer="stairs", generator="stairs", id="stairs", name="Stairs",
             width=1.25, to="O1"),
        polygon([SHAFT], layer="elevators", generator="elevator", id="lift", name="Lift",
                to="O1"),
        zone("o0-toilet", box(10.5, 8.5, 12.75, 10.75), "amenity", amenity="toilet",
             name="Toilet", people="hidden"),
        zone("o0-coffee", box(27.5, 8.5, 29.5, 10), "amenity", amenity="coffee", name="Coffee"),
        zone("o0-exit", box(22.9, 8.4, 24.9, 9.2), "amenity", amenity="exit", name="Entrance"),
        zone("o0-muster", box(2, 2, 8, 8), "amenity", amenity="muster_point",
             name="Muster point"),
        desk("desk-a1", 12.5, 18),
        desk("desk-a2", 15, 18),
        desk("desk-b1", 19, 18),
        desk("desk-r1", 26.5, 13),
        clock("tc-o0", 21.6, 8.7, "TCR-OFF0"),
    ]  # fmt: skip
    return {"type": "FeatureCollection", "features": features}


def first() -> dict[str, Any]:
    """O1: two offices and a toilet off a corridor, and the canteen the stairs and the
    elevator come up into."""
    features = [
        *building("o1"),
        partition("o1-w-offices", (10.3, 11), (21, 11)),
        partition("o1-w-cd", (17, 11), (17, 19.7)),
        partition("o1-w-canteen", (21, 8.3), (21, 19.7)),
        partition("o1-w-toilet", (13, 8.3), (13, 11)),
        opening("o1-toilet-door", (13, 9.2), (13, 10.2), "door"),
        opening("o1-office-c-door", (14, 11), (15, 11), "door"),
        opening("o1-office-d-door", (18.5, 11), (19.5, 11), "door"),
        opening("o1-canteen-door", (21, 9.2), (21, 10.4), "door"),
        opening("o1-win-c1", (12, 19.85), (14, 19.85), "window"),
        opening("o1-win-c2", (10.15, 15), (10.15, 17), "window"),
        opening("o1-win-d", (18.2, 19.85), (19.8, 19.85), "window"),
        opening("o1-win-canteen1", (23, 8.15), (25, 8.15), "window"),
        opening("o1-win-canteen2", (26, 8.15), (28.5, 8.15), "window"),
        opening("o1-win-canteen3", (29.85, 10), (29.85, 13), "window"),
        room("o1-office-c", box(10.3, 11.05, 16.95, 19.7), "1.01", "Office C", "office"),
        room("o1-office-d", box(17.05, 11.05, 20.95, 19.7), "1.02", "Office D", "office"),
        room("o1-toilet-room", box(10.3, 8.3, 12.95, 10.95), "1.03", "Toilet", "toilet"),
        room("o1-corridor", box(13.05, 8.3, 20.95, 10.95), "1.04", "Corridor", "corridor"),
        room("o1-canteen-room", box(21.05, 8.3, 29.7, 19.7), "1.05", "Canteen", "canteen"),
        zone("o1-toilet", box(10.5, 8.5, 12.75, 10.75), "amenity", amenity="toilet",
             name="Toilet", people="hidden"),
        zone("o1-canteen", box(22, 9, 29, 15), "amenity", amenity="break_area",
             name="Canteen"),
        zone("o1-coffee", box(27.5, 15.3, 29.5, 16.5), "amenity", amenity="coffee",
             name="Coffee"),
        desk("desk-c1", 12.5, 18),
        desk("desk-c2", 15, 18),
        desk("desk-d1", 19, 18),
        clock("tc-o1", 25, 15.8, "TCR-OFF1"),
    ]  # fmt: skip
    return {"type": "FeatureCollection", "features": features}


def street() -> dict[str, Any]:
    """OS: the street south of the grounds, 0.5 m below them, the vehicles' dock and the
    ramp up to the grounds (iteration 21)."""
    features = [
        polygon(box(0, -14, 40, 0), layer="floor", generator="floor", id="os-street",
                use="yard"),
        polygon(box(14, -10, 20, -5), layer="floor", generator="floor", id="os-dock",
                use="dock", name="Dock"),
        line(*RAMP, layer="ramps", generator="ramp", id="ramp", name="Entrance ramp",
             width=1.5, to="O0"),
    ]  # fmt: skip
    return {"type": "FeatureCollection", "features": features}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    sketches = (
        ("o0-sketch.geojson", ground()),
        ("o1-sketch.geojson", first()),
        ("os-sketch.geojson", street()),
    )
    for name, sketch in sketches:
        (OUT / name).write_text(json.dumps(sketch, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {OUT / name}")
