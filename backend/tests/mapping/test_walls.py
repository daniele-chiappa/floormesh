"""Walls that meet (ADR-0062): runs noded where walls touch, faces meeting at the nodes,
the taller (then the thicker) owning a corner, no gap and no overlap."""

import itertools
import json
import math
from typing import Any

import pytest
import shapely
from hypothesis import example, given, settings
from hypothesis import strategies as st

from floormesh.core.phrases import Phrase, phrase_of
from floormesh.mapping.builder import SitePipeline
from floormesh.mapping.manifest import SiteManifest
from floormesh.mapping.walls import (
    ARC_SAGITTA,
    MITRE_LIMIT,
    TOLERANCE,
    Run,
    WallLine,
    arc_points,
    curved,
    resolve,
)
from tests.editing.vectors import close, vectors

LOOSE = 1e-5
"""Square metres: polygons are on a micrometre grid, their slanted edges off by as much."""

ROUNDED = 1e-6
"""Metres: how far a slanted face on the micrometre grid may be off its line, so that what
is missing along it is a strip thinner than twice this. Along 50 m of slanted faces such
strips add up to more than `LOOSE`."""

GRID = 1e-7
"""Metres: what the checks unite they unite on this grid, as GEOS's overlay misreads
rectangles sharing an edge on one line, with ends differing in their last bits."""


def polygons(result: dict[str, list[Run]]) -> list[shapely.Polygon]:
    return [part for runs in result.values() for run in runs for part in run.parts]


def overlap(result: dict[str, list[Run]]) -> float:
    """On the grid too: two runs sharing a slanted face, one of them in pieces, can be read
    as overlapping whole one way round (`a ∩ b`) and not at all the other."""
    pairs = itertools.combinations(polygons(result), 2)
    return sum(a.intersection(b, grid_size=GRID).area for a, b in pairs)


def union(result: dict[str, list[Run]]) -> Any:
    return shapely.union_all(polygons(result))


def bodies(lines: list[WallLine], extended: float = 0.0) -> Any:
    """Each segment of each wall alone, square at its ends, or `extended` past them."""
    pieces = []
    for line in lines:
        left, right = line.offsets
        points = [p for i, p in enumerate(line.points) if i == 0 or p != line.points[i - 1]]
        if line.closed and len(points) > 1 and points[0] == points[-1]:
            points.pop()
        if line.closed and len(points) > 2:  # a closed wall goes round
            points.append(points[0])
        for (x1, y1), (x2, y2) in itertools.pairwise(points):
            length = math.hypot(x2 - x1, y2 - y1)
            if length <= TOLERANCE:
                continue
            dx, dy = (x2 - x1) / length, (y2 - y1) / length
            nx, ny = -dy, dx
            a = (x1 - dx * extended, y1 - dy * extended)
            b = (x2 + dx * extended, y2 + dy * extended)
            pieces.append(
                shapely.Polygon(
                    [
                        (a[0] - nx * right, a[1] - ny * right),
                        (b[0] - nx * right, b[1] - ny * right),
                        (b[0] + nx * left, b[1] + ny * left),
                        (a[0] + nx * left, a[1] + ny * left),
                    ]
                )
            )
    return shapely.union_all(pieces, grid_size=GRID)


class TestJoins:
    def test_an_l_of_two_walls_is_the_mitred_path(self) -> None:
        lines = [WallLine("a", ((0, 0), (10, 0)), 0.2), WallLine("b", ((10, 0), (10, 5)), 0.2)]
        result = resolve(lines)

        path = shapely.LineString([(0, 0), (10, 0), (10, 5)])
        expected = path.buffer(0.1, cap_style="flat", join_style="mitre")
        assert union(result).symmetric_difference(expected).area < 1e-9
        assert overlap(result) < 1e-9

    def test_a_closed_wall_and_four_walls_around_a_room_alike(self) -> None:
        ring = ((0, 0), (10, 0), (10, 6), (0, 6))
        one = resolve([WallLine("r", ring, 0.3, closed=True)])
        four = resolve([WallLine(f"s{i}", (ring[i], ring[(i + 1) % 4]), 0.3) for i in range(4)])

        expected = shapely.LinearRing(ring).buffer(0.15, join_style="mitre")
        assert [len(runs) for runs in one.values()] == [4]  # a run a side
        for result in (one, four):
            assert union(result).symmetric_difference(expected).area < 1e-9
            assert overlap(result) < 1e-9

    def test_crossing_walls_are_cut_at_their_crossing(self) -> None:
        lines = [WallLine("a", ((0, 0), (10, 0)), 0.2), WallLine("b", ((5, -3), (5, 3)), 0.2)]
        result = resolve(lines)

        assert [len(result[k]) for k in ("a", "b")] == [2, 2]
        assert union(result).symmetric_difference(bodies(lines)).area < 1e-9
        assert overlap(result) < 1e-9

    def test_a_wall_changing_thickness_steps_square_at_the_node(self) -> None:
        result = resolve(
            [WallLine("a", ((0, 0), (5, 0)), 0.3), WallLine("b", ((5, 0), (10, 0)), 0.1)]
        )

        assert result["a"][0].polygon.bounds == pytest.approx((0, -0.15, 5, 0.15))
        assert result["b"][0].polygon.bounds == pytest.approx((5, -0.05, 10, 0.05))

    def test_a_free_end_is_square(self) -> None:
        [run] = resolve([WallLine("a", ((0, 0), (4, 0)), 0.2)])["a"]

        assert run.polygon.equals(shapely.box(0, -0.1, 4, 0.1))

    def test_a_sharp_outer_corner_is_bevelled_past_the_limit(self) -> None:
        # Nearly back on itself: the mitre would reach about 11 thicknesses out.
        lines = [WallLine("a", ((0, 0), (10, 0)), 0.2), WallLine("b", ((10, 0), (0, 1)), 0.2)]
        result = resolve(lines)

        assert union(result).bounds[2] <= 10 + MITRE_LIMIT * 0.2  # mitred: past 12 m
        assert overlap(result) < 1e-9

    def test_an_end_within_the_tolerance_of_a_line_meets_it(self) -> None:
        lines = [
            WallLine("host", ((0, 0), (10, 0)), 0.3),
            WallLine("p", ((5, TOLERANCE / 2), (5, 4)), 0.1),
        ]
        result = resolve(lines)

        assert len(result["host"]) == 2  # cut where the partition meets it
        assert result["p"][0].polygon.bounds[1] == pytest.approx(0.15, abs=TOLERANCE)

    def test_walls_drawn_on_one_another_leave_one(self) -> None:
        line = ((0, 0), (10, 0))
        result = resolve([WallLine("a", line, 0.2), WallLine("b", line, 0.2)])

        assert (len(result["a"]), result["b"]) == (1, [])


class TestOwners:
    def test_the_taller_turns_the_corner_whole(self) -> None:
        result = resolve(
            [
                WallLine("tall", ((0, 0), (10, 0)), 0.2, top=6),
                WallLine("low", ((0, 0), (0, 5)), 0.2, top=3),
            ]
        )

        assert result["tall"][0].polygon.equals(shapely.box(-0.1, -0.1, 10, 0.1))
        assert result["low"][0].polygon.equals(shapely.box(-0.1, 0.1, 0.1, 5))

    def test_a_partition_stops_at_the_face_of_a_thicker_or_taller_wall(self) -> None:
        for top in (3.0, 2.5):  # as high but thinner, or lower too
            result = resolve(
                [
                    WallLine("host", ((0, 0), (10, 0)), 0.3, top=3),
                    WallLine("p", ((5, 0), (5, 4)), 0.1, top=top),
                ]
            )

            assert result["p"][0].polygon.equals(shapely.box(4.95, 0.15, 5.05, 4))
            assert overlap(result) < 1e-9

    def test_a_taller_wall_goes_through_a_lower_one(self) -> None:
        result = resolve(
            [
                WallLine("low", ((0, 0), (10, 0)), 0.2, top=3),
                WallLine("tall", ((5, 0), (5, 4)), 0.2, top=6),
            ]
        )

        assert result["tall"][0].polygon.equals(shapely.box(4.9, -0.1, 5.1, 4))

    def test_a_partition_against_an_outer_wall_drawn_on_its_outer_face(self) -> None:
        outer = WallLine(
            "outer", ((0, 0), (10, 0), (10, 6), (0, 6)), 0.3, side="left", closed=True
        )  # counter-clockwise: inside, on its left
        result = resolve([outer, WallLine("p", ((5, 0), (5, 6)), 0.1)])

        partition = shapely.box(4.95, 0.3, 5.05, 5.7)
        assert result["p"][0].polygon.equals(partition)
        rooms = shapely.box(0.3, 0.3, 9.7, 5.7).difference(partition)
        assert (
            union(result).symmetric_difference(shapely.box(0, 0, 10, 6).difference(rooms)).area
            < 1e-9
        )


def near_nodes(lines: list[WallLine], thickness: float) -> Any:
    """Around each node of the lines, as far as faces `thickness` thick meet at its sharpest
    angle."""
    segments = [
        shapely.LineString([a, b])
        for line in lines
        for a, b in itertools.pairwise(
            [*line.points, line.points[0]] if line.closed else line.points
        )
        if a != b
    ]
    noded = shapely.node(shapely.MultiLineString(segments))
    leaving: dict[tuple[float, float], list[float]] = {}
    for part in shapely.get_parts(noded):
        if part.is_empty:
            continue
        (x1, y1), (x2, y2) = part.coords[0], part.coords[-1]
        leaving.setdefault((x1, y1), []).append(math.atan2(y2 - y1, x2 - x1))
        leaving.setdefault((x2, y2), []).append(math.atan2(y1 - y2, x1 - x2))
    disks = []
    for node, angles in leaving.items():
        angles.sort()
        gaps = [b - a for a, b in itertools.pairwise([*angles, angles[0] + 2 * math.pi])]
        sharpest = max(min(gaps), 1e-3)
        disks.append(
            shapely.Point(node).buffer(2 * thickness / math.sin(min(sharpest, math.pi) / 2))
        )
    return shapely.union_all(disks)


@st.composite
def floors_of_walls(draw: st.DrawFn) -> list[WallLine]:
    lines = []
    for i in range(draw(st.integers(1, 5))):
        count = draw(st.integers(2, 4))
        points = draw(
            st.lists(
                st.tuples(st.integers(0, 6), st.integers(0, 6)),
                min_size=count,
                max_size=count,
            )
        )
        lines.append(
            WallLine(
                f"w{i}",
                tuple((float(x), float(y)) for x, y in points),
                draw(st.sampled_from([0.1, 0.2, 0.3])),
                draw(st.sampled_from(["axis", "left", "right"])),
                closed=count > 2 and draw(st.booleans()),
                top=draw(st.sampled_from([3.0, 6.0])),
            )
        )
    return lines


@settings(max_examples=300, deadline=None)
@given(floors_of_walls())
@example(  # a run on its face through a node, its neighbour's face meeting it behind
    [
        WallLine("w0", ((5.0, 1.0), (2.0, 0.0), (3.0, 0.0)), 0.3, "right"),
        WallLine("w1", ((4.0, 3.0), (2.0, 0.0)), 0.1, "left"),
    ]
)
@example(  # a wall going back along another's slanted run: long slanted faces, rounded
    [
        WallLine("w0", ((0.0, 0.0), (0.0, 1.0), (5.0, 6.0)), 0.1),
        WallLine("w1", ((0.0, 1.0), (5.0, 6.0), (3.0, 0.0), (0.0, 1.0)), 0.1),
    ]
)
@example(  # walls crossing every which way: the reach's buffer comes out of GEOS invalid
    [
        WallLine("w0", ((0.0, 4.0), (4.0, 4.0), (3.0, 3.0)), 0.1, "left", closed=True),
        WallLine("w1", ((0.0, 0.0), (0.0, 1.0), (0.0, 2.0)), 0.1, closed=True),
        WallLine("w2", ((4.0, 4.0), (4.0, 0.0), (0.0, 6.0), (0.0, 3.0)), 0.2, "left", closed=True),
        WallLine("w3", ((0.0, 5.0), (3.0, 0.0), (6.0, 5.0)), 0.1, closed=True),
        WallLine("w4", ((0.0, 0.0), (0.0, 1.0)), 0.3),
    ]
)
def test_walls_meet_with_no_gap_no_overlap_and_nothing_sticking_out(
    lines: list[WallLine],
) -> None:
    result = resolve(lines)
    pieces = polygons(result)
    thickest = max(line.thickness for line in lines)

    assert all(p.is_valid and p.area > 0 for p in pieces)
    assert overlap(result) < LOOSE
    joined = shapely.union_all(pieces, grid_size=GRID)
    # Every wall all there away from where lines meet: there a face, a mitre or a bevel ends
    # what of a neighbour's end would stick out past them (the cases above are exact). The
    # sharper the angle at a node, the further from it its faces meet. Strips along slanted
    # faces thinner than their rounding are not missing.
    missing = bodies(lines).difference(joined).difference(near_nodes(lines, thickest))
    assert missing.buffer(-ROUNDED).area < LOOSE
    # A buffer of a valid union may come out invalid ("nested shells"), and a difference
    # with it fails: made valid, its area is the same.
    reach = shapely.make_valid(bodies(lines, MITRE_LIMIT * thickest).buffer(1e-6))
    assert joined.difference(reach).area < LOOSE  # no spike past the mitre limit


def ring(polygon: shapely.Polygon) -> list[list[float]]:
    """A polygon's outline as the vectors keep it: counter-clockwise, from its lowest
    vertex, without the points that lie on a straight edge, rounded to the micrometre."""
    points = [p for p in shapely.orient_polygons(polygon).exterior.coords[:-1]]
    kept = [
        b
        for a, b, c in zip(
            [points[-1], *points[:-1]], points, [*points[1:], points[0]], strict=True
        )
        if abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > 1e-12
    ]
    first = min(range(len(kept)), key=lambda i: (kept[i][1], kept[i][0]))
    return [[round(x, 6), round(y, 6)] for x, y in kept[first:] + kept[:first]]


@pytest.mark.parametrize("case", vectors("walls")["cases"], ids=lambda c: c["about"])
def test_the_cases_the_editor_joins_walls_by(case: dict[str, Any]) -> None:
    lines = [
        WallLine(
            w["id"],
            tuple((x, y) for x, y in w["points"]),
            w["thickness"],
            w.get("side", "axis"),
            closed=w.get("closed", False),
            top=w.get("top", 3.0),
            tops=tuple(w["tops"]) if "tops" in w else None,
        )
        for w in case["walls"]
    ]
    result = resolve(lines)

    assert all(part.is_valid for runs in result.values() for run in runs for part in run.parts)
    close(
        {key: [ring(part) for run in runs for part in run.parts] for key, runs in result.items()},
        case["runs"],
    )


class TestBuilt:
    """A floor's walls that meet, as the pipeline builds them."""

    @staticmethod
    def build(*features: dict[str, Any], rules: list[dict[str, Any]] | None = None) -> Any:
        sketch = {"type": "FeatureCollection", "features": list(features)}
        manifest = SiteManifest.model_validate(
            {
                "site": "s",
                "floors": [{"id": "A1", "sources": [{"file": "sketch/A1.geojson"}]}],
                "layer_rules": rules or [],
            }
        )
        data = {"sketch/A1.geojson": json.dumps(sketch).encode()}
        return SitePipeline().build(manifest, data).floors["A1"]

    @staticmethod
    def feature(coordinates: Any, **properties: Any) -> dict[str, Any]:
        closed = coordinates[0] == coordinates[-1]
        geometry = (
            {"type": "Polygon", "coordinates": [coordinates]}
            if closed
            else {"type": "LineString", "coordinates": coordinates}
        )
        return {"type": "Feature", "geometry": geometry, "properties": properties}

    def walls(self, floor: Any) -> dict[str, Any]:
        return {p.id: p for p in floor.scene.primitives if p.kind == "wall"}

    def test_a_building_s_walls_meet_run_by_run_across_layers(self) -> None:
        room = [[0, 0], [10, 0], [10, 6], [0, 6], [0, 0]]
        floor = self.build(
            self.feature(room, layer="walls", generator="wall", id="outer",
                         building="b1", thickness=0.3, side="inside", height=4),
            self.feature([[5, 0], [5, 6]], layer="walls", generator="wall", id="inner",
                         building="b1", thickness=0.1),
            self.feature([[10, 3], [16, 3]], layer="fences", generator="wall", id="fence",
                         join=True, thickness=0.05, height=2),
        )  # fmt: skip
        walls = self.walls(floor)

        assert sorted(walls) == [
            "fence", "inner", "outer", *(f"outer:r{n}" for n in range(2, 8))
        ]  # fmt: skip
        volumes = [shapely.Polygon(w.shape, w.holes) for w in walls.values()]
        assert sum(a.intersection(b).area for a, b in itertools.combinations(volumes, 2)) < 1e-9
        assert shapely.Polygon(walls["inner"].shape).equals(shapely.box(4.95, 0.3, 5.05, 5.7))
        assert shapely.Polygon(walls["fence"].shape).bounds == (10, 2.975, 16, 3.025)
        assert walls["outer:r2"].properties | {"line": None} == {
            "thickness": 0.3, "side": "inside", "wall": "outer", "building": "b1", "line": None,
        }  # fmt: skip
        assert floor.warnings == []

    def test_walls_drawn_before_build_as_they_did(self) -> None:
        floor = self.build(
            self.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="old"),
            self.feature([[5, 0], [5, 4]], layer="walls", generator="wall", id="new",
                         join=True),
        )  # fmt: skip
        walls = self.walls(floor)

        assert walls["old"].properties == {"thickness": 0.2}
        assert shapely.Polygon(walls["old"].shape).equals(shapely.box(0, -0.1, 10, 0.1))
        # Not in the network, the old wall is met by nothing: the new one ends square on its line.
        assert shapely.Polygon(walls["new"].shape).equals(shapely.box(4.9, 0, 5.1, 4))

    def test_the_rule_s_parameters_hold_for_walls_that_meet(self) -> None:
        rules = [{"match": "^walls$", "generator": "wall", "params": {"thickness": 0.4}}]
        floor = self.build(
            self.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="a", join=True),
            self.feature([[10, 0], [10, 5]], layer="walls", generator="wall", id="b",
                         join=True),
            rules=rules,
        )  # fmt: skip

        joined = shapely.union_all([shapely.Polygon(w.shape) for w in self.walls(floor).values()])
        path = shapely.LineString([(0, 0), (10, 0), (10, 5)])
        expected = path.buffer(0.2, cap_style="flat", join_style="mitre")
        assert joined.symmetric_difference(expected).area < 1e-9

    def test_an_opening_cuts_the_run_it_stands_in(self) -> None:
        floor = self.build(
            self.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="w",
                         join=True),
            self.feature([[5, 0], [5, 4]], layer="walls", generator="wall", id="p", join=True),
            self.feature([[7, 0], [8, 0]], layer="openings", generator="door", id="door"),
        )  # fmt: skip
        ids = {p.id for p in floor.scene.primitives}
        [door] = [p for p in floor.scene.primitives if p.id == "door"]

        assert {"w", "w:r2", "w:r2:2", "door:lintel"} <= ids
        assert door.properties["walls"] == ["w:r2"]

    def test_a_wall_drawn_on_walls_that_take_its_place_is_said(self) -> None:
        floor = self.build(
            self.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="a",
                         join=True, height=6),
            self.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="b",
                         join=True),
        )  # fmt: skip

        assert sorted(self.walls(floor)) == ["a"]
        assert floor.warnings == [
            "layer 'walls': b: drawn on walls that take its place: nothing is left"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="warning.wall.nothingLeft", params={"wall": "b", "layer": "walls"}
        )


class TestHeights:
    """A wall's segments of their own heights (iteration 19): a run as high as its segment."""

    def test_each_run_is_as_high_as_its_segment_its_lintel_up_to_its_top(self) -> None:
        room = [[0, 0], [10, 0], [10, 6], [0, 6], [0, 0]]
        floor = TestBuilt.build(
            TestBuilt.feature(room, layer="walls", generator="wall", id="outer", building="b1",
                              thickness=0.3, side="inside", height=3, heights=[None, 4.5, None, 3]),
            TestBuilt.feature([[10, 2], [10, 3]], layer="openings", generator="door", id="door"),
        )  # fmt: skip
        walls = TestBuilt().walls(floor)
        [lintel] = [p for p in floor.scene.primitives if p.id == "door:lintel"]

        east = [w for w in walls.values() if {x for x, _ in w.properties["line"]} == {10}]
        assert {w.height for w in east} == {4.5}
        assert {w.height for w in walls.values() if w not in east} == {3}
        # The east segment, the taller, turns both its corners whole.
        assert shapely.union_all([shapely.Polygon(w.shape) for w in east]).bounds == (9.7, 0, 10, 6)
        assert (lintel.base_z, lintel.base_z + lintel.height) == (2.1, 4.5)
        assert floor.warnings == []

    def test_a_wall_meeting_no_other_is_built_as_its_runs(self) -> None:
        floor = TestBuilt.build(
            TestBuilt.feature([[0, 0], [10, 0], [10, 5]], layer="walls", generator="wall",
                              id="w", heights=[2, None]),
        )  # fmt: skip
        walls = TestBuilt().walls(floor)

        assert {k: w.height for k, w in walls.items()} == {"w": 2, "w:r2": 3}
        assert shapely.Polygon(walls["w:r2"].shape).bounds == (9.9, -0.1, 10.1, 5)

    @pytest.mark.parametrize("heights", [[3], [3, 0], [3, "high"], [True, None], "3, 4"])
    def test_heights_not_one_a_segment_of_metres_are_said(self, heights: Any) -> None:
        floor = TestBuilt.build(
            TestBuilt.feature([[0, 0], [10, 0], [10, 5]], layer="walls", generator="wall",
                              id="w", heights=heights),
        )  # fmt: skip

        assert {w.height for w in TestBuilt().walls(floor).values()} == {3}
        assert floor.warnings == [
            "layer 'walls': w: heights ignored, not one a segment, each none or metres: "
            "3 m high all along"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="warning.wall.heightsIgnored", params={"wall": "w", "height": 3.0, "layer": "walls"}
        )


class TestTypes:
    """Kinds of walls (ADR-0062): a wall's own values, else its type's, else the rule's."""

    def build(self, *features: dict[str, Any], types: list[dict[str, Any]] | None = None) -> Any:
        sketch = {"type": "FeatureCollection", "features": list(features)}
        manifest = SiteManifest.model_validate(
            {
                "site": "s",
                "floors": [{"id": "A1", "height": 4.5, "sources": [{"file": "sketch/A1.geojson"}]}],
                "wall_types": types or [],
            }
        )
        data = {"sketch/A1.geojson": json.dumps(sketch).encode()}
        return SitePipeline().build(manifest, data).floors["A1"]

    def test_a_wall_takes_its_type_s_values_unless_it_says_otherwise(self) -> None:
        line = [[0, 0], [10, 0]]
        floor = self.build(
            TestBuilt.feature(line, layer="walls", generator="wall", id="m", type="masonry-30"),
            TestBuilt.feature([[0, 5], [10, 5]], layer="walls", generator="wall", id="own",
                              type="masonry-30", thickness=0.4, to_storey=False, height=2),
            TestBuilt.feature([[0, 9], [10, 9]], layer="walls", generator="wall", id="f",
                              type="fence-2"),
        )  # fmt: skip
        walls = {p.id: p for p in floor.scene.primitives if p.kind == "wall"}

        assert (walls["m"].height, walls["m"].properties["thickness"]) == (4.5, 0.3)
        assert walls["m"].style.fill == "#a39a8f"
        assert (walls["own"].height, walls["own"].properties["thickness"]) == (2, 0.4)
        assert walls["f"].height == 2.0
        assert walls["f"].properties["keep_whole"] is True
        assert walls["f"].properties["type"] == "fence-2"

    def test_exposed_bricks_show_on_the_faces_a_wall_says(self) -> None:
        floor = self.build(
            TestBuilt.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="b",
                              type="brick-25", finish_on="left"),
            TestBuilt.feature([[0, 5], [10, 5]], layer="walls", generator="wall", id="both",
                              type="brick-25"),
        )  # fmt: skip
        walls = {p.id: p for p in floor.scene.primitives if p.kind == "wall"}

        assert (walls["b"].properties["finish"], walls["b"].properties["finish_on"]) == (
            "brick",
            "left",
        )
        assert walls["both"].properties["finish_on"] == "both"

    def test_never_cut_down_or_always_low_the_wall_s_word_over_its_type_s(self) -> None:
        line = TestBuilt.feature
        floor = self.build(
            line([[0, 0], [10, 0]], layer="walls", generator="wall", id="glass", type="glass-12"),
            line([[0, 2], [10, 2]], layer="walls", generator="wall", id="low", type="masonry-30",
                 always_low="true"),
            line([[0, 4], [10, 4]], layer="walls", generator="wall", id="fence", type="fence-2",
                 always_low=True),
            line([[0, 6], [10, 6]], layer="walls", generator="wall", id="open", type="fence-2",
                 keep_whole=False),
            line([[0, 8], [10, 8]], layer="walls", generator="wall", id="both", keep_whole=True,
                 always_low=True),
        )  # fmt: skip
        walls = {p.id: p for p in floor.scene.primitives if p.kind == "wall"}
        said = {
            key: {k: walls[key].properties.get(k) for k in ("keep_whole", "always_low")}
            for key in walls
        }

        assert said["glass"] == {"keep_whole": True, "always_low": None}
        assert (walls["glass"].style.opacity, walls["low"].style.opacity) == (0.35, 1)
        assert said["low"] == {"keep_whole": None, "always_low": True}
        assert said["fence"] == {"keep_whole": None, "always_low": True}  # its own word wins
        assert said["open"] == {"keep_whole": None, "always_low": None}
        assert said["both"] == {"keep_whole": True, "always_low": None}
        assert floor.warnings == [
            "layer 'walls': both: never cut down and always low at once: never cut down"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="warning.wall.cutFlagsBoth", params={"wall": "both", "layer": "walls"}
        )

    def test_a_lintel_says_what_its_wall_does(self) -> None:
        floor = self.build(
            TestBuilt.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="w",
                              type="brick-25", building="b1", join=True, finish_on="right"),
            TestBuilt.feature([[4, 0], [5, 0]], layer="openings", generator="door", id="d",
                              height=2.1),
        )  # fmt: skip
        lintel = next(p for p in floor.scene.primitives if p.kind == "lintel")

        assert lintel.properties == {
            "opening": "d", "wall": "w", "building": "b1", "type": "brick-25",
            "finish": "brick", "finish_on": "right",
        }  # fmt: skip

    def test_a_floor_says_how_high_its_storey_is(self) -> None:
        floor = self.build().scene.floor

        # The top floor: its buildings' ceilings as high as its storey, on the slab's default.
        assert (floor.height, floor.slab, floor.ceiling) == (4.5, 0.25, 4.5)

    def test_a_map_s_own_type_and_an_unknown_one(self) -> None:
        floor = self.build(
            TestBuilt.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="p",
                              type="partition-8"),
            TestBuilt.feature([[0, 5], [10, 5]], layer="walls", generator="wall", id="u",
                              type="nowhere"),
            types=[{"id": "partition-8", "name": "Partition", "thickness": 0.08, "height": 2.6}],
        )  # fmt: skip
        walls = {p.id: p for p in floor.scene.primitives if p.kind == "wall"}

        assert (walls["p"].height, walls["p"].properties["thickness"]) == (2.6, 0.08)
        assert walls["u"].properties == {"thickness": 0.2}  # the rule's values
        assert floor.warnings == [
            "layer 'walls': u: wall type 'nowhere' unknown: the rule's values"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="warning.wall.typeUnknown",
            params={"wall": "u", "type": "nowhere", "layer": "walls"},
        )


class TestArcs:
    """Arcs of walls (ADR-0062): DXF bulges, drawn as chords."""

    def test_an_arc_s_points_lie_on_its_circle_turning_the_way_its_bulge_says(self) -> None:
        quarter = math.tan(math.pi / 8)  # a quarter of a circle
        left = arc_points((0, 0), (10, 10), quarter)
        right = arc_points((0, 0), (10, 10), -quarter)

        assert len(left) == len(right) == 17  # 90° in steps of no more than 5°: 18 chords
        # Counter-clockwise from (0, 0) round (0, 10): the arc bows to the chord's right.
        assert all(math.dist(p, (0, 10)) == pytest.approx(10) for p in left)
        assert all(math.dist(p, (10, 0)) == pytest.approx(10) for p in right)
        assert arc_points((0, 0), (10, 10), 0) == []

    def test_a_wide_arc_has_chords_within_a_centimetre_of_it(self) -> None:
        bulge = math.tan(math.radians(20) / 4)  # 20° of a circle of 286 m
        points = [(0.0, 0.0), *arc_points((0, 0), (100, 0), bulge), (100.0, 0.0)]
        radius = 100 / (2 * math.sin(math.radians(10)))
        sagitta = max(
            radius * (1 - math.cos(math.asin(math.dist(a, b) / (2 * radius))))
            for a, b in itertools.pairwise(points)
        )

        assert sagitta <= ARC_SAGITTA + 1e-9

    def test_curved_lines_and_rings(self) -> None:
        half = math.tan(math.pi / 4)  # half a circle
        line = curved([(0, 0), (4, 0), (4, 4)], [0, half], closed=False)
        ring = curved([(0, 0), (4, 0), (4, 4)], [0, 0, half], closed=True)

        assert line[:2] == [(0, 0), (4, 0)]
        assert line[-1] == (4, 4)
        assert len(line) > 3
        assert ring[:3] == [(0, 0), (4, 0), (4, 4)]
        assert len(ring) > 3  # the closing arc

    def test_an_arc_wall_is_built_as_its_curve(self) -> None:
        half = math.tan(math.pi / 4)  # a semicircle of radius 5 from (0, 0) to (10, 0)
        for join in (False, True):
            floor = TestBuilt.build(
                TestBuilt.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="arc",
                                  thickness=0.2, bulges=[half], join=join),
            )  # fmt: skip
            area = sum(
                shapely.Polygon(p.shape, p.holes).area
                for p in floor.scene.primitives
                if p.kind == "wall"
            )

            ring = math.pi * (5.1**2 - 4.9**2) / 2  # half a ring 0.2 wide
            assert area == pytest.approx(ring, rel=2e-3)  # chords cut the ring's curve

    def test_bulges_not_one_a_segment_are_said(self) -> None:
        floor = TestBuilt.build(
            TestBuilt.feature([[0, 0], [10, 0]], layer="walls", generator="wall", id="w",
                              bulges=[0.5, 0.5]),
        )  # fmt: skip

        assert floor.warnings == [
            "layer 'walls': w: bulges ignored, not one number a segment: drawn straight"
        ]
        assert phrase_of(floor.warnings[0]) == Phrase(
            key="warning.wall.bulgesIgnored", params={"wall": "w", "layer": "walls"}
        )


@pytest.mark.parametrize("case", vectors("arcs")["cases"], ids=lambda c: c["about"])
def test_the_arcs_the_editor_draws(case: dict[str, Any]) -> None:
    close(
        [list(p) for p in arc_points(tuple(case["a"]), tuple(case["b"]), case["bulge"])],
        case["points"],
    )
