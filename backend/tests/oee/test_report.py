"""The OEE of entities and places over periods, its losses and reasons (ADR-0055)."""

from datetime import UTC, datetime, timedelta

import pytest

from floormesh.energy.report import Period
from floormesh.oee.report import Producer, build_report
from floormesh.widgets.models import OeeSpec
from floormesh.widgets.totals import TotalRow

DAY1 = datetime(2026, 10, 5, tzinfo=UTC)
DAY2 = DAY1 + timedelta(days=1)
PERIODS = [
    Period(start=DAY1, end=DAY2, label="2026-10-05"),
    Period(start=DAY2, end=DAY2 + timedelta(days=1), label="2026-10-06"),
]
OEE = OeeSpec.model_validate(
    {
        "running": "attributes.phase == 'running'",
        "stopped": "attributes.phase == 'stopped'",
        "reason": "attributes.reason",
        "pieces": "pieces",
        "scrap": "scrap",
        "cycle": "60s",
        "reasons": [
            {"id": "material", "label": "Material", "category": "material"},
            {"id": "jam", "label": "Jam", "category": "breakdown"},
        ],
    }
)


def producer(entity_id: str, places: set[str]) -> Producer:
    return Producer(entity_id, "workbench", OEE, "pieces", "scrap", frozenset(places))


def total(name: str) -> str:
    if name in ("pieces", "scrap"):
        return name  # the widget's own totals
    return "oee." + name.replace("_", ".")  # stop_jam: oee.stop.jam


def rows(entity_id: str, at: datetime, **values: float) -> list[TotalRow]:
    """A day's totals, in its 08:00 hour."""
    ts = at + timedelta(hours=8)
    return [
        TotalRow(entity_id, total(name), ts, "workbench", value, 0, value)
        for name, value in values.items()
    ]


def test_entities_places_losses_and_reasons() -> None:
    a = rows("wb-a", DAY1, planned=28_800, run=21_600, stop_material=3_600, setup=1_800,
             micro=600, ideal=18_000, pieces=300, scrap=15)  # fmt: skip
    b = rows("wb-b", DAY1, planned=28_800, run=14_400, stop_jam=7_200, stop=1_800,
             ideal=14_400, pieces=240, scrap=0)  # fmt: skip
    a2 = rows("wb-a", DAY2, planned=28_800, run=28_800, ideal=28_800, pieces=480, scrap=0)
    stops: dict[tuple[str, str | None], int] = {  # how many began, as the stops kept say
        ("wb-a", "material"): 1,
        ("wb-b", "jam"): 2,
        ("wb-b", None): 1,
    }
    report = build_report(
        [*a, *b, *a2],
        stops,
        PERIODS,
        [producer("wb-a", {"hall", "cell-a"}), producer("wb-b", {"hall"})],
        ["hall", "cell-a", "empty"],
        by="day",
        timezone="UTC",
        subject=None,
    )
    by_id = {s.id: s for s in report.entities}
    first = by_id["wb-a"]
    assert first.planned == (8, 8)
    assert first.availability == (0.75, 1)
    assert first.performance == pytest.approx((0.8333, 1), rel=1e-3)
    assert first.quality == (0.95, 1)
    assert first.oee[0] == pytest.approx(0.75 * 18_000 / 21_600 * 0.95, rel=1e-3)
    assert by_id["wb-b"].oee == (0.5, None)  # nothing planned on the second day
    assert first.whole.planned == 16
    assert first.whole.availability == 0.875
    # The first day's sums: 10 h run of 16, 9 h ideal, 525 good pieces of 540.
    assert report.overall.oee == pytest.approx((0.625 * 0.9 * 525 / 540, 1), abs=1e-4)
    assert report.overall.availability == (0.625, 1)
    assert report.overall.whole.availability == 0.75  # 18 h run of 24
    places = {s.id: s for s in report.places}
    assert set(places) == {"hall", "cell-a"}  # an empty place has no OEE
    hall = places["hall"]
    assert hall.availability[0] == pytest.approx(36_000 / 57_600)  # a ratio of the sums
    assert hall.kind is None

    losses = [(loss.kind, loss.category, loss.hours) for loss in report.losses]
    assert losses == [
        ("planned", None, 24),
        ("stop", "breakdown", 2),
        ("stop", "material", 1),
        ("stop", "unspecified", 0.5),
        ("setup", None, 0.5),
        ("unaccounted", None, 2),  # half an hour of wb-a's first day, 1.5 of wb-b's
        ("run", None, 18),
        ("short_stops", None, 0.1667),
        ("speed", None, 0.8333),
        ("ideal", None, 17),
        ("scrap", None, 0.25),  # wb-a's ideal time for the 15 pieces it scrapped of 780
        ("good", None, 16.75),
    ]
    pareto = [(r.reason, r.label, r.category, r.hours, r.stops) for r in report.pareto]
    assert pareto == [
        ("jam", "Jam", "breakdown", 2, 2),
        ("material", "Material", "material", 1, 1),
        (None, "No reason", "unspecified", 0.5, 1),
    ]


def test_the_losses_of_one_subject() -> None:
    a = rows("wb-a", DAY1, planned=3_600, run=3_600, ideal=3_600, pieces=60)
    b = rows("wb-b", DAY1, planned=3_600, stop=3_600)
    report = build_report(
        [*a, *b],
        {},
        PERIODS,
        [producer("wb-a", {"cell-a"}), producer("wb-b", {"cell-b"})],
        ["cell-a", "cell-b"],
        by="day",
        timezone="UTC",
        subject="cell-b",
    )
    assert report.subject == "cell-b"
    assert report.losses[0].hours == 1
    assert [r.reason for r in report.pareto] == [None]
    nothing = build_report([], {}, PERIODS, [], [], by="day", timezone="UTC", subject=None)
    assert (nothing.losses, nothing.pareto, nothing.entities) == ((), (), ())


def test_a_reason_given_afterwards_takes_all_of_the_stop() -> None:
    """The stop's time moved from no reason to the one given: no reason is left with
    nothing, and is no row."""
    moved = [
        *rows("wb-a", DAY1, planned=3_600, run=3_000, stop_material=600),
        TotalRow("wb-a", "oee.stop", DAY1 + timedelta(hours=8), "workbench", 600, 0, 600),
        TotalRow("wb-a", "oee.stop", DAY1 + timedelta(hours=8), "workbench", -600, 0, 0),
    ]
    given: dict[tuple[str, str | None], int] = {("wb-a", "material"): 1}
    report = build_report(
        moved, given, PERIODS, [producer("wb-a", set())], [], by="day", timezone="UTC",
        subject=None,
    )  # fmt: skip
    assert [(r.reason, r.stops) for r in report.pareto] == [("material", 1)]
    assert [loss.category for loss in report.losses if loss.kind == "stop"] == ["material"]


def test_a_reason_given_afterwards_leaves_no_reason_not_even_a_float_s_error() -> None:
    """The stop's time written minute by minute, then moved at once: what is left to no
    reason (2.8e-14 s here) is nothing, and is no row."""
    hour = DAY1 + timedelta(hours=8)
    written = [
        TotalRow("wb-a", "oee.stop", hour, "workbench", seconds, 0, seconds)
        for seconds in (12.3, 60.0, 60.0, 0.4)
    ]
    moved = [
        *rows("wb-a", DAY1, planned=3_600, run=3_467.3, stop_material=132.7),
        *written,
        TotalRow("wb-a", "oee.stop", hour, "workbench", -132.7, 0, 0),
    ]
    left = 0.0
    for row in written:  # as the figures add them up (sum() would make up for the error)
        left += row.growth
    assert left - 132.7 != 0
    given: dict[tuple[str, str | None], int] = {("wb-a", "material"): 1}
    report = build_report(
        moved, given, PERIODS, [producer("wb-a", set())], [], by="day", timezone="UTC",
        subject=None,
    )  # fmt: skip
    assert [(r.reason, r.stops) for r in report.pareto] == [("material", 1)]
    assert [loss.category for loss in report.losses if loss.kind == "stop"] == ["material"]
