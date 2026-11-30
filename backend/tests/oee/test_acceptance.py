"""Iteration 14's criterion 9 (ADR-0055): a shift's OEE as worked out by hand."""

from floormesh.energy.report import Period
from floormesh.oee.report import Producer, build_report
from floormesh.widgets.totals import TotalRow
from tests.oee.test_engine import at, bench, calendar, engine, producing


def test_a_shift_as_worked_out_by_hand() -> None:
    """06:00 to 14:00, a planned break 10:00 to 10:15: 465 minutes planned.

    - 06:00 setup of order A (60 s a piece); 06:30 running: 80 pieces, 4 scrapped;
    - 08:00 stopped for material; 08:20 running: 90 pieces more;
    - 10:15 setup of order B (30 s a piece); 10:45 running: 300 pieces, 6 scrapped;
    - 13:30 stopped, nobody says why, to the end of the shift.

    Setup 60 minutes, run 355, stopped 50 (20 for material, 30 for no reason). Ideal time
    80 + 90 minutes at 60 s and 150 at 30 s: 320 minutes. 470 pieces, 460 good.
    """
    oee = engine(
        producing(scrap=True, cycle="60s", cycle_of="attributes.cycle_time"),
        schedule=calendar(),
    )
    steps = [
        (at(6), "setup", 0, 0, 60, None),
        (at(6, 30), "running", 0, 0, 60, None),
        (at(8), "stopped", 80, 4, 60, "material"),
        (at(8, 20), "running", 80, 4, 60, None),
        (at(10), "running", 170, 4, 60, None),  # the break: running, but not planned
        (at(10, 15), "setup", 170, 4, 30, None),
        (at(10, 45), "running", 170, 4, 30, None),
        (at(13, 30), "stopped", 470, 10, 30, None),
    ]
    for when, phase, pieces, scrap, cycle, reason in steps:
        oee.observe(bench(phase, pieces, scrap=scrap, cycle_time=cycle, reason=reason), when)
    oee.tick(at(14))
    counted = [  # the widget's own totals count the pieces
        TotalRow("wb-1", "pieces", at(13), "workbench", 470, 0, 3600),
        TotalRow("wb-1", "scrap", at(13), "workbench", 10, 0, 3600),
    ]
    shift = Period(start=at(6), end=at(14), label="2026-10-12 day")
    producer = Producer("wb-1", "workbench", producing().oee, "pieces", "scrap", frozenset())
    report = build_report(
        [*oee.take(), *counted], {}, [shift], [producer], [], by="shift", timezone="UTC",
        subject=None,
    )  # fmt: skip

    whole = report.overall.whole
    assert whole.planned == 465 / 60
    assert (whole.availability, whole.performance, whole.quality) == (
        round(355 / 465, 4),
        round(320 / 355, 4),
        round(460 / 470, 4),
    )
    assert whole.oee == round(355 / 465 * 320 / 355 * 460 / 470, 4)  # 67.35 %
    hours = {(loss.kind, loss.category): loss.hours for loss in report.losses}
    assert hours[("stop", "unspecified")] == 0.5
    assert hours[("stop", "other")] == round(20 / 60, 4)  # not among the widget's reasons
    assert hours[("setup", None)] == 1
    assert hours[("unaccounted", None)] == 0
    assert hours[("ideal", None)] == round(320 / 60, 3)
    assert hours[("good", None)] == round(320 / 60 * 460 / 470, 3)  # the scrap's time out
