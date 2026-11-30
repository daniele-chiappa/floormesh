import math
import time

import pytest
from pydantic import ValidationError

from floormesh.mapping.calibration import CalibrationError, fit_similarity
from floormesh.mapping.manifest import LayerRule, SiteManifest, SourceSpec
from floormesh.mapping.wall_types import BUILT_IN, wall_types


def manifest(**overrides: object) -> SiteManifest:
    fields: dict[str, object] = {
        "site": "demo",
        "floors": [{"id": "A1", "sources": [{"file": "maps/a1.svg"}]}],
        "layer_rules": [
            {
                "match": "(?i)^zone[:_-](?P<type>\\w+)$",
                "generator": "zone",
                "params": {"opacity": 0.2},
            },
            {"match": "(?i)^walls$", "generator": "wall"},
            {"match": ".*", "generator": "passthrough"},
        ],
    }
    fields.update(overrides)
    return SiteManifest.model_validate(fields)


class TestManifest:
    def test_first_matching_rule_wins_and_groups_become_params(self) -> None:
        site = manifest()

        rule, params = site.rule_for("zone:danger") or (None, {})
        assert rule is not None
        assert (rule.generator, params) == ("zone", {"opacity": 0.2, "type": "danger"})
        assert site.rule_for("WALLS") is not None
        assert site.rule_for("WALLS")[0].generator == "wall"  # type: ignore[index]
        assert site.rule_for("anything")[0].generator == "passthrough"  # type: ignore[index]

    def test_without_a_catch_all_unknown_layers_match_nothing(self) -> None:
        assert (
            manifest(layer_rules=[{"match": "^walls$", "generator": "wall"}]).rule_for("x") is None
        )

    @pytest.mark.parametrize("path", ["/etc/passwd", "../other/site.svg", "maps/../../x.dxf", ""])
    def test_source_files_stay_inside_the_site(self, path: str) -> None:
        with pytest.raises(ValidationError, match="relative path"):
            SourceSpec(file=path)

    def test_invalid_or_huge_patterns_are_rejected(self) -> None:
        with pytest.raises(ValidationError, match="invalid regular expression"):
            LayerRule(match="(unclosed", generator="wall")
        with pytest.raises(ValidationError, match="longer than"):
            LayerRule(match="a" * 201, generator="wall")

    def test_patterns_that_could_backtrack_are_refused_saying_why(self) -> None:
        with pytest.raises(ValidationError, match="lookaround is not supported"):
            LayerRule(match="^zone(?!:office)", generator="zone")
        with pytest.raises(ValidationError, match="backreferences are not supported"):
            LayerRule(match="^(a|b)-\\1$", generator="wall")
        with pytest.raises(ValidationError, match="lookaround is not supported"):
            SourceSpec.model_validate({"file": "a.dxf", "blocks_as_points": ["(?<=x)door"]})

    def test_a_pattern_runs_in_time_linear_in_the_layer_name(self) -> None:
        # Backtracking would try about 2^24 ways to split the a's before giving up: seconds.
        rule = LayerRule(match="^(a+)+$", generator="wall")

        started = time.monotonic()
        assert rule.search("a" * 24 + "!") is None
        assert time.monotonic() - started < 0.5

    def test_floors_are_unique_and_may_start_without_sources(self) -> None:
        floor = {"id": "A1", "sources": [{"file": "a.svg"}]}
        with pytest.raises(ValidationError, match="duplicate floor"):
            manifest(floors=[floor, floor])
        # A floor drawn from scratch has no drawing until its sketch is saved.
        assert manifest(floors=[{"id": "A1"}]).floors[0].sources == ()

    def test_a_storey_is_as_high_as_it_says_else_up_to_the_floor_above(self) -> None:
        site = manifest(
            floors=[
                {"id": "A0", "elevation": 0},
                {"id": "M", "elevation": 3.5, "height": 2.5},  # a mezzanine says its own
                {"id": "A1", "elevation": 6},
            ]
        )
        heights = [site.storey_height(floor) for floor in site.floors]

        assert heights == [3.5, 2.5, None]  # the top floor does not say
        with pytest.raises(ValidationError, match="height"):
            manifest(floors=[{"id": "A0", "height": 0}])

    def test_a_floor_s_slab_and_its_buildings_ceilings(self) -> None:
        site = manifest(
            floors=[
                {"id": "A0", "elevation": 0},
                {"id": "M", "elevation": 3.5, "height": 2.5, "slab": 0.15},
                {"id": "A1", "elevation": 6, "height": 4},
                {"id": "R", "elevation": 10, "slab": 0},
            ]
        )

        assert [site.slab(floor) for floor in site.floors] == [0.25, 0.15, 0.25, 0]
        # Under the slab of the floor above; as high as its storey at the top, and when a
        # storey says less than the gap; none when its height is not known.
        assert [site.ceiling(floor) for floor in site.floors] == [3.35, 2.25, 4, None]
        alone = manifest(floors=[{"id": "A0", "height": 3}])
        assert alone.ceiling(alone.floors[0]) == 3
        with pytest.raises(ValidationError, match="slab"):
            manifest(floors=[{"id": "A0", "slab": -0.1}])

    def test_a_wall_type_is_cut_down_one_way_and_lets_some_light_through(self) -> None:
        kind = {"id": "satin", "name": "Satin glass", "thickness": 0.1}

        assert manifest(wall_types=[{**kind, "opacity": 0.7}]).wall_types[0].opacity == 0.7
        with pytest.raises(ValidationError, match="never cut down and always low"):
            manifest(wall_types=[{**kind, "keep_whole": True, "always_low": True}])
        with pytest.raises(ValidationError, match="opacity"):
            manifest(wall_types=[{**kind, "opacity": 0}])

    def test_a_map_s_wall_types_are_its_own_over_the_built_in_ones(self) -> None:
        site = manifest(wall_types=[{"id": "drywall-10", "name": "Our drywall", "thickness": 0.12}])
        types = wall_types(site)

        assert types["drywall-10"].thickness == 0.12  # the map's version
        assert types["masonry-30"].to_storey  # built in
        assert {t.id for t in BUILT_IN} == {
            "masonry-30", "drywall-10", "fence-2", "glass-12", "sandwich-10", "concrete-20",
            "brick-25",
        }  # fmt: skip
        with pytest.raises(ValidationError, match="duplicate wall type"):
            manifest(wall_types=[{"id": "x", "name": "X", "thickness": 0.1}] * 2)

    def test_files_are_listed_once(self) -> None:
        site = manifest(
            floors=[
                {"id": "A1", "sources": [{"file": "b.dxf"}, {"file": "a.svg"}]},
                {"id": "A2", "sources": [{"file": "a.svg"}]},
            ]
        )

        assert site.files == ["a.svg", "b.dxf"]
        assert SourceSpec(file="maps/A1.DXF").extension == "dxf"


class TestCalibration:
    def test_two_anchors_fit_scale_rotation_and_translation(self) -> None:
        fit = fit_similarity([(0, 0), (10, 0)], [(5, 5), (5, 6)])  # scale 0.1, +90 degrees

        assert fit.residual == pytest.approx(0, abs=1e-9)
        assert fit.transform.point(10, 10) == pytest.approx((4, 6))

    def test_extra_anchors_are_least_squares(self) -> None:
        angle = math.radians(30)
        source = [(0.0, 0.0), (100.0, 0.0), (0.0, 50.0), (100.0, 50.0)]
        target = [
            (2 + 0.05 * (x * math.cos(angle) - y * math.sin(angle)),
             3 + 0.05 * (x * math.sin(angle) + y * math.cos(angle)))
            for x, y in source
        ]  # fmt: skip
        target[3] = (target[3][0] + 0.2, target[3][1])  # one anchor drawn 20 cm off

        fit = fit_similarity(source, target)

        assert 0.05 < fit.residual < 0.2
        assert fit.transform.point(0, 0) == pytest.approx((2, 3), abs=0.1)

    @pytest.mark.parametrize(
        ("source", "target", "message"),
        [
            ([(0, 0)], [(1, 1)], "at least 2 anchors"),
            ([(1, 1), (1, 1)], [(0, 0), (5, 5)], "same point"),
            ([(0, 0), (1, 1)], [(0, 0)], "both drawing and site"),
        ],
    )
    def test_degenerate_anchors(
        self, source: list[tuple[float, float]], target: list[tuple[float, float]], message: str
    ) -> None:
        with pytest.raises(CalibrationError, match=message):
            fit_similarity(source, target)
