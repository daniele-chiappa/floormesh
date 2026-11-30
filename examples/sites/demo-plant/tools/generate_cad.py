"""Write the demo's CAD plan and the sketch traced over it (`cad/maps/`, iteration 15).

`c1-plan.dxf` is the kind of plan a site hands over, in millimetres: two halls with
double-line walls broken at their doors, a covered link between them, columns, 160 racks
inserted as a block (one row as a block array, a MINSERT), forklifts, the hatched loading
area, door symbols, texts, dimensions and a north arrow 25° off the drawing's up. A layer
of furniture is turned off and the old layout frozen, as in CAD; the title block lies far
off. `../cad/site.yaml` imports it with the rules of ADR-0057: what CAD hides and the
annotations stay out, the racks are their blocks' footprints, the forklifts are dropped and
the title block is cropped away.

`c1-sketch.geojson` is what an editor traced over it: the floors, the walls on their
centre lines, the dock doors, the gates of the link, the doors, and the zones; their ids
start with `cad-`, as ids of zones and openings are unique across maps.

Run it from the repository root after changing the layout:

    docker compose run --rm tools bash -c \\
        'cd backend && uv run python ../examples/sites/demo-plant/tools/generate_cad.py'
"""

import json
from pathlib import Path
from typing import Any

import ezdxf
from ezdxf import units
from ezdxf.enums import TextEntityAlignment
from ezdxf.layouts import BlockLayout, Modelspace

MAPS = Path(__file__).resolve().parents[1] / "cad" / "maps"
M = 1000  # millimetres per metre
WALL = 0.3

HALL_A = (0.0, 0.0, 72.0, 36.0)
HALL_B = (78.0, 3.0, 126.0, 33.0)
LINK = (15.0, 21.0)
"""The covered link between the halls: its south and north sides."""

DOCKS = [(10.0, 14.0), (18.0, 22.0), (26.0, 30.0), (34.0, 38.0)]
DOOR_A = (5.0, 6.0)
"""A door in hall A's west wall, from y to y."""
DOOR_B = (100.0, 101.0)
"""A door in hall B's north wall, from x to x."""

RACK_ROWS = [12.0, 17.6, 23.2, 28.8]
"""The south edge of each double row: two racks 1.1 m deep back to back, an aisle of 3.4 m."""

RACK_X, BAYS, BAY, DEPTH = 8.0, 20, 2.7, 1.1
NORTH = 25.0
"""Degrees counter-clockwise from the drawing's up to north, as the site's `north` says."""


def mm(*point: float) -> tuple[float, ...]:
    return tuple(round(value * M, 1) for value in point)


def blocks(doc: ezdxf.document.Drawing) -> None:
    rack: BlockLayout = doc.blocks.new("RACK-2700")
    rack.add_lwpolyline([mm(0, 0), mm(BAY, 0), mm(BAY, DEPTH), mm(0, DEPTH)], close=True)
    for x in (0.1, 1.4):  # two pallets
        rack.add_lwpolyline(
            [mm(x, 0.15), mm(x + 1.2, 0.15), mm(x + 1.2, 0.95), mm(x, 0.95)], close=True
        )
    forklift = doc.blocks.new("FORKLIFT")
    forklift.add_lwpolyline([mm(0, 0), mm(2.4, 0), mm(2.4, 1.2), mm(0, 1.2)], close=True)
    for y in (0.3, 0.9):  # the forks
        forklift.add_line(mm(2.4, y), mm(3.5, y))
    door = doc.blocks.new("DOOR-1000")  # a leaf and its swing, hinged at the origin
    door.add_line(mm(0, 0), mm(0, 1.0))
    door.add_arc(mm(0, 0), 1.0 * M, 0, 90)
    sectional = doc.blocks.new("SECTIONAL-4000")  # the door's track across the opening
    sectional.add_lwpolyline([mm(0, -0.1), mm(4.0, -0.1), mm(4.0, 0.1), mm(0, 0.1)], close=True)
    north = doc.blocks.new("NORTH-ARROW")
    north.add_lwpolyline([mm(0, 0), mm(0.6, -0.4), mm(0, 1.6), mm(-0.6, -0.4)], close=True)
    north.add_text("N", height=0.5 * M).set_placement(
        mm(0, 2.0), align=TextEntityAlignment.MIDDLE_CENTER
    )


def walls(
    msp: Modelspace,
    box: tuple[float, float, float, float],
    gaps: dict[str, list[tuple[float, float]]],
) -> None:
    """A hall's walls as their two faces, broken at `gaps` (side: spans along it), with
    the jambs drawn across each gap."""
    x0, y0, x1, y1 = box
    attribs = {"layer": "A-WALL"}
    sides = {
        "south": ((x0, y0), (x1, y0), (0, 1)),
        "east": ((x1, y0), (x1, y1), (-1, 0)),
        "north": ((x1, y1), (x0, y1), (0, -1)),
        "west": ((x0, y1), (x0, y0), (1, 0)),
    }
    for side, (a, b, (nx, ny)) in sides.items():
        along = 0 if a[1] == b[1] else 1
        start, end = sorted((a[along], b[along]))
        cuts = sorted(gaps.get(side, []))
        spans, at = [], start
        for gap_start, gap_end in cuts:
            spans.append((at, gap_start))
            at = gap_end
        spans.append((at, end))
        for face in (0.0, WALL):  # the outer face, then the inner one
            offset = (a[0] + nx * face, a[1] + ny * face)
            for s, e in spans:
                # The inner face stops at the inner corners.
                s2 = s + WALL if face and s == start else s
                e2 = e - WALL if face and e == end else e
                p, q = list(offset), list(offset)
                p[along], q[along] = s2, e2
                msp.add_line(mm(*p), mm(*q), dxfattribs=attribs)
        for gap_start, gap_end in cuts:  # jambs
            for at in (gap_start, gap_end):
                p, q = list(a), [a[0] + nx * WALL, a[1] + ny * WALL]
                p[along] = q[along] = at
                msp.add_line(mm(*p), mm(*q), dxfattribs=attribs)


def plan() -> ezdxf.document.Drawing:
    doc = ezdxf.new("R2018", setup=False)
    doc.units = units.MM
    doc.header["$TDCREATE"] = doc.header["$TDUPDATE"] = 2461333.0  # fixed: stable output
    doc.header["$FINGERPRINTGUID"] = "{8C0F6A4E-15C1-4D6B-9C3A-15A7B0C1D2E3}"
    doc.header["$VERSIONGUID"] = "{8C0F6A4E-15C1-4D6B-9C3A-15A7B0C1D2E4}"
    for name, color in [
        ("A-WALL", 7), ("A-DOOR", 3), ("A-COLS", 8), ("RACKS", 5), ("FORKLIFTS", 30),
        ("ZONE-LOADING", 2), ("A-ANNO-TEXT", 1), ("A-DIMS", 1), ("A-ANNO", 1),
        ("FURNITURE", 4), ("OLD-LAYOUT", 9), ("TITLE", 7),
    ]:  # fmt: skip
        doc.layers.add(name, color=color)
    doc.layers.get("FURNITURE").off()  # turned off in CAD: hidden
    doc.layers.get("OLD-LAYOUT").freeze()  # frozen in CAD: hidden
    blocks(doc)
    msp = doc.modelspace()

    # Hall A: docks on its south side, the link on its east, a door on its west.
    walls(msp, HALL_A, {"south": DOCKS, "east": [LINK], "west": [DOOR_A]})
    # Hall B: the link on its west side, a door on its north.
    walls(msp, HALL_B, {"west": [LINK], "north": [DOOR_B]})
    # The link: a wall each side, from hall to hall.
    for y, face in ((LINK[0], -WALL), (LINK[1], WALL)):
        for offset in (0.0, face):
            msp.add_line(mm(72.0, y + offset), mm(78.0, y + offset), dxfattribs={"layer": "A-WALL"})

    for n, (x0, x1) in enumerate(DOCKS, start=1):
        msp.add_blockref("SECTIONAL-4000", mm(x0, 0.0), dxfattribs={"layer": "A-DOOR"})
        msp.add_text(
            f"DOCK {n}", height=0.6 * M, dxfattribs={"layer": "A-ANNO-TEXT"}
        ).set_placement(mm((x0 + x1) / 2, -1.5), align=TextEntityAlignment.MIDDLE_CENTER)
    msp.add_blockref("DOOR-1000", mm(WALL, DOOR_A[0]), dxfattribs={"layer": "A-DOOR"})
    msp.add_blockref(
        "DOOR-1000", mm(DOOR_B[0], 33.0 - WALL), dxfattribs={"layer": "A-DOOR", "rotation": -90}
    )

    # Columns: hall A along its docks' staging, hall B on a grid.
    for x, y in [(x, 10.0) for x in (12.0, 24.0, 36.0, 48.0, 60.0)] + [
        (x, y) for x in (90.0, 102.0, 114.0) for y in (12.0, 24.0)
    ]:
        h = 0.2
        msp.add_lwpolyline(
            [mm(x - h, y - h), mm(x + h, y - h), mm(x + h, y + h), mm(x - h, y + h)],
            close=True,
            dxfattribs={"layer": "A-COLS"},
        )

    # Racks: four double rows of twenty; the first row is one block array (a MINSERT).
    for row, south in enumerate(RACK_ROWS):
        for back in (0.0, DEPTH):
            y = south + back
            if row == 0 and back == 0.0:
                array = msp.add_blockref("RACK-2700", mm(RACK_X, y), dxfattribs={"layer": "RACKS"})
                array.grid(size=(1, BAYS), spacing=(DEPTH * M, BAY * M))
                continue
            for bay in range(BAYS):
                msp.add_blockref(
                    "RACK-2700", mm(RACK_X + bay * BAY, y), dxfattribs={"layer": "RACKS"}
                )

    # Forklifts parked east of the docks: dropped on import.
    for n in range(4):
        msp.add_blockref(
            "FORKLIFT", mm(46.0 + n * 3.5, 1.5), dxfattribs={"layer": "FORKLIFTS", "rotation": 90}
        )

    # The loading area, hatched: a zone by the layer's name.
    hatch = msp.add_hatch(color=2, dxfattribs={"layer": "ZONE-LOADING"})
    hatch.paths.add_polyline_path([mm(8.0, 1.0), mm(40.0, 1.0), mm(40.0, 8.0), mm(8.0, 8.0)])

    # Hall B's benches on a layer turned off, the old layout on a frozen one.
    for n in range(6):
        x = 84.0 + n * 6.0
        msp.add_lwpolyline(
            [mm(x, 26.0), mm(x + 3.0, 26.0), mm(x + 3.0, 27.5), mm(x, 27.5)],
            close=True,
            dxfattribs={"layer": "FURNITURE"},
        )
    for n in range(8):
        y = 6.0 + n * 3.0
        msp.add_line(mm(82.0, y), mm(120.0, y), dxfattribs={"layer": "OLD-LAYOUT"})

    # Annotations: names, a note, dimensions and the north arrow.
    for text, at in (("HALL A - STORAGE", (36.0, 10.8)), ("HALL B - ASSEMBLY", (102.0, 18.0))):
        msp.add_text(text, height=1.0 * M, dxfattribs={"layer": "A-ANNO-TEXT"}).set_placement(
            mm(*at), align=TextEntityAlignment.MIDDLE_CENTER
        )
    msp.add_mtext(
        "Racks: 2700 x 1100,\\Pfive levels", dxfattribs={"layer": "A-ANNO-TEXT", "char_height": 400}
    ).set_location(mm(64.0, 34.0))
    for p1, p2, base in (((0.0, 0.0), (72.0, 0.0), -4.0), ((78.0, 3.0), (126.0, 3.0), -4.0)):
        dimension = msp.add_linear_dim(
            base=mm(p1[0], base),
            p1=mm(*p1),
            p2=mm(*p2),
            dimstyle="Standard",
            dxfattribs={"layer": "A-DIMS"},
        )
        dimension.render()
    msp.add_blockref(
        "NORTH-ARROW", mm(-4.0, 40.0), dxfattribs={"layer": "A-ANNO", "rotation": NORTH}
    )

    # The title block, far off: cropped away on import.
    msp.add_lwpolyline(
        [mm(300.0, 0.0), mm(390.0, 0.0), mm(390.0, 60.0), mm(300.0, 60.0)],
        close=True,
        dxfattribs={"layer": "TITLE"},
    )
    msp.add_text("FLOORMESH DEMO - HALLS A AND B", height=2.0 * M, dxfattribs={"layer": "TITLE"})
    return doc


def feature(geometry: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return {"type": "Feature", "geometry": geometry, "properties": properties}


def box(x0: float, y0: float, x1: float, y1: float) -> list[list[list[float]]]:
    return [[[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]]


def line(*points: tuple[float, float], **properties: Any) -> dict[str, Any]:
    return feature({"type": "LineString", "coordinates": [list(p) for p in points]}, **properties)


def sketch() -> dict[str, Any]:
    """What an editor traced over the plan: in site metres, which here are the plan's."""
    half = WALL / 2
    ax0, ay0, ax1, ay1 = HALL_A
    bx0, by0, bx1, by1 = HALL_B
    features = [
        feature({"type": "Polygon", "coordinates": box(ax0, ay0, ax1, ay1)},
                layer="floor", generator="floor", id="cad-floor-hall-a", name="Hall A"),
        feature({"type": "Polygon", "coordinates": box(bx0, by0, bx1, by1)},
                layer="floor", generator="floor", id="cad-floor-hall-b", name="Hall B"),
        feature({"type": "Polygon", "coordinates": box(ax1, LINK[0], bx0, LINK[1])},
                layer="floor", generator="floor", id="cad-floor-link", name="Link"),
    ]  # fmt: skip
    # Walls on the centre lines of the plan's double lines.
    for wall_id, (x0, y0, x1, y1) in (("cad-walls-hall-a", HALL_A), ("cad-walls-hall-b", HALL_B)):
        features.append(
            feature(
                {"type": "Polygon", "coordinates": box(x0 + half, y0 + half, x1 - half, y1 - half)},
                layer="walls", generator="wall", id=wall_id, mode="outline", thickness=WALL,
                height=8.0,
            )
        )  # fmt: skip
    for wall_id, y in (
        ("cad-wall-link-south", LINK[0] - half),
        ("cad-wall-link-north", LINK[1] + half),
    ):
        features.append(
            line((ax1 - half, y), (bx0 + half, y), layer="walls", generator="wall", id=wall_id,
                 thickness=WALL, height=5.0)
        )  # fmt: skip
    # Openings, jamb to jamb, their front on the right: outside, or towards hall B.
    for n, (x0, x1) in enumerate(DOCKS, start=1):
        features.append(
            line((x0, ay0 + half), (x1, ay0 + half), layer="openings",
                 generator="sectional-door", id=f"cad-dock-{n}", name=f"Dock {n}")
        )  # fmt: skip
    features += [
        line((ax1 - half, LINK[0]), (ax1 - half, LINK[1]), layer="openings", generator="gate",
             id="cad-gate-link-a", name="Link, hall A"),
        line((bx0 + half, LINK[1]), (bx0 + half, LINK[0]), layer="openings", generator="gate",
             id="cad-gate-link-b", name="Link, hall B"),
        line((ax0 + half, DOOR_A[1]), (ax0 + half, DOOR_A[0]), layer="openings",
             generator="door", id="cad-door-hall-a", name="Hall A, west door"),
        line((DOOR_B[0], by1 - half), (DOOR_B[1], by1 - half), layer="openings",
             generator="door", id="cad-door-hall-b", name="Hall B, north door"),
    ]  # fmt: skip
    # Zones: the racks', the forklifts' parking (the plan's forklifts are dropped), hall B.
    rack_east = RACK_X + BAYS * BAY
    features += [
        feature({"type": "Polygon", "coordinates": box(RACK_X - 1.5, 11.0, rack_east + 1.5, 32.5)},
                layer="zone:storage", generator="zone", id="cad-storage-a", type="storage",
                name="Racks"),
        feature({"type": "Polygon", "coordinates": box(45.0, 0.6, 61.0, 5.0)},
                layer="zone:parking", generator="zone", id="cad-parking-a", type="parking",
                name="Forklift parking"),
        feature({"type": "Polygon", "coordinates": box(bx0 + 1.0, by0 + 1.0, bx1 - 1.0, by1 - 1.0)},
                layer="zone:assembly", generator="zone", id="cad-assembly-b", type="assembly",
                name="Assembly"),
    ]  # fmt: skip
    return {"type": "FeatureCollection", "features": features}


def main() -> None:
    MAPS.mkdir(parents=True, exist_ok=True)
    plan().saveas(MAPS / "c1-plan.dxf")
    text = json.dumps(sketch(), indent=1) + "\n"
    (MAPS / "c1-sketch.geojson").write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
