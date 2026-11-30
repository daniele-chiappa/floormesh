"""An OEE worked out from the sums of a period (ADR-0055)."""

import pytest

from floormesh.oee.figures import Figures, figures, live


def test_the_three_ratios_and_their_product() -> None:
    found = figures(
        [
            ("oee.planned", 28_800),
            ("oee.run", 21_600),
            ("oee.setup", 1_800),
            ("oee.stop", 600),
            ("oee.stop.material", 2_400),
            ("oee.micro", 300),
            ("oee.ideal", 17_280),
            ("pieces", 400),
            ("scrap", 20),
            ("energy", 99),  # not the OEE's
        ],
        pieces="pieces",
        scrap="scrap",
    )
    assert found.availability == pytest.approx(0.75)
    assert found.performance == pytest.approx(0.8)
    assert found.quality == pytest.approx(0.95)
    assert found.oee == pytest.approx(0.57)
    assert found.stops == {None: 600, "material": 2_400}
    assert found.unaccounted == 28_800 - 21_600 - 1_800 - 3_000
    assert found.good == 380
    assert live(found) == {"availability": 0.75, "performance": 0.8, "quality": 0.95, "oee": 0.57}


def test_nothing_planned_nothing_run_no_pieces() -> None:
    assert Figures().oee is None
    idle = figures([("oee.planned", 3600)], pieces="pieces", scrap=None)
    assert (idle.availability, idle.performance, idle.quality, idle.oee) == (0, None, None, 0)
    running = figures([("oee.planned", 3600), ("oee.run", 3600)], pieces="p", scrap=None)
    assert running.oee is None  # no pieces: no quality yet


def test_places_add_their_entities_up() -> None:
    a = figures([("oee.planned", 3600), ("oee.run", 3600), ("oee.ideal", 3600), ("p", 10)],
                pieces="p", scrap=None)  # fmt: skip
    b = figures([("oee.planned", 3600), ("oee.run", 0)], pieces="p", scrap=None)
    both = Figures().add(a).add(b)
    assert both.availability == pytest.approx(0.5)  # of the sums, not the mean of the ratios
    assert both.oee == pytest.approx(0.5)
