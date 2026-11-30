"""Baselines and savings (ADR-0048): a model of energy by production, and what it expects."""

from datetime import date

import pytest
from pydantic import ValidationError

from floormesh.energy.baselines import BaselineError, fit, savings
from floormesh.energy.indicators import BaselineSpec, EnergyFile


def test_a_regression_finds_what_does_not_depend_on_production() -> None:
    production = [float(p) for p in range(100, 130)]
    energy = [200 + 0.5 * p for p in production]  # 200 a day, 0.5 a piece

    model = fit("regression", energy, production)

    assert (model.intercept, model.slope) == pytest.approx((200, 0.5))
    assert model.r2 == pytest.approx(1)
    assert model.cv_rmse == pytest.approx(0, abs=1e-9)
    assert model.days == 30
    assert model.expected(110) == pytest.approx(255)


def test_a_ratio_and_the_days_left_out() -> None:
    production: list[float | None] = [*([100.0] * 20), 0.0, None]
    energy: list[float | None] = [*([50.0] * 20), 10.0, 12.0]
    measured: list[float | None] = [*([1.0] * 19), 0.5, 1.0, 1.0]  # a day half measured

    model = fit("ratio", energy, production, measured)

    assert (model.intercept, model.slope, model.days) == (0, 0.5, 19)  # no production: out
    assert model.r2 is None
    with pytest.raises(BaselineError, match="3 days measured whole: a baseline needs 14"):
        fit("ratio", [1.0] * 3, [1.0] * 3)
    with pytest.raises(BaselineError, match="production did not change"):
        fit("regression", [1.0] * 20, [5.0] * 20)


def test_a_regression_leaves_out_the_days_nothing_was_made() -> None:
    """Two weeks shut, machines off and the lights on, are another regime: in the fit
    they would pull the line down to them (ADR-0050)."""
    production = [float(p) for p in range(100, 130)]
    energy = [200 + 0.5 * p for p in production]

    model = fit("regression", [*energy, *([40.0] * 14)], [*production, *([0.0] * 14)])

    assert (model.intercept, model.slope, model.days) == pytest.approx((200, 0.5, 30))


def test_savings_add_up_days_into_periods() -> None:
    model = fit("regression", [200 + 0.5 * p for p in range(100, 130)], list(range(100, 130)))
    production: list[float | None] = [100.0, 120.0, None, 110.0]
    energy: list[float | None] = [240.0, 270.0, 300.0, 250.0]

    found = savings(model, energy, production, groups=[0, 0, 1, 1], periods=3)

    assert found.expected == [pytest.approx(250 + 260), pytest.approx(255), None]
    assert found.measured == [510.0, 250.0, None]  # the day without production counts in neither
    assert found.saving == [pytest.approx(0), pytest.approx(5), None]
    assert found.cusum == [pytest.approx(0), pytest.approx(5), pytest.approx(5)]
    assert found.idle == [None, None, None]


def test_the_days_nothing_was_made_are_told_apart() -> None:
    model = fit("ratio", [50.0] * 20, [100.0] * 20)
    production: list[float | None] = [100.0, 0.0, 0.0, 100.0]
    energy: list[float | None] = [45.0, 12.0, 8.0, 50.0]

    found = savings(model, energy, production, groups=[0, 0, 1, 1], periods=2)

    # A shut day is neither expected nor measured against the model: a ratio expects
    # nothing of it, and it would count whole as more used.
    assert found.expected == [pytest.approx(50), pytest.approx(50)]
    assert found.measured == [45.0, 50.0]
    assert found.saving == [pytest.approx(5), pytest.approx(0)]
    assert found.idle == [12.0, 8.0]
    shut = savings(model, [12.0], [0.0], groups=[0], periods=1)
    assert (shut.production, shut.expected, shut.measured) == ([0.0], [None], [None])
    assert shut.idle == [12.0]


def test_reference_periods_in_dates_or_days_ago() -> None:
    spec = BaselineSpec.model_validate(
        {"id": "b", "indicator": "i", "from": "-395d", "to": "-30d", "model": "ratio"}
    )
    assert spec.period(date(2026, 10, 7)) == (date(2025, 9, 7), date(2026, 9, 7))
    dated = BaselineSpec.model_validate({"id": "b", "indicator": "i", "from": "2025-01-01",
                                         "to": "2026-01-01"})  # fmt: skip
    assert dated.period(date(2030, 1, 1)) == (date(2025, 1, 1), date(2026, 1, 1))
    assert not spec.from_first
    assert not dated.from_first


def test_reference_periods_from_the_first_day_of_the_meters_totals() -> None:
    """`first+366d` stays put as days go by: the demo's reference is the year before its
    intervention however long the stack runs (ADR-0051)."""
    spec = BaselineSpec.model_validate(
        {"id": "b", "indicator": "i", "from": "first", "to": "first+366d"}
    )
    assert spec.from_first
    first = date(2025, 9, 6)
    for today in (date(2026, 10, 7), date(2027, 6, 1)):
        assert spec.period(today, first) == (first, date(2026, 9, 7))
    # No totals yet: from today, a period with nothing measured in it.
    assert spec.period(date(2026, 10, 7)) == (date(2026, 10, 7), date(2027, 10, 8))
    with pytest.raises(ValidationError, match="`to` is not after `from`"):
        BaselineSpec.model_validate({"id": "b", "indicator": "i", "from": "first+5d",
                                     "to": "first+5d"})  # fmt: skip
    with pytest.raises(ValidationError):
        BaselineSpec.model_validate({"id": "b", "indicator": "i", "from": "first-5d",
                                     "to": "first+5d"})  # fmt: skip
    mixed = BaselineSpec.model_validate({"id": "b", "indicator": "i", "from": "first",
                                         "to": "2026-01-01"})  # fmt: skip
    with pytest.raises(ValueError, match="`to` is not after `from`"):
        mixed.period(date(2026, 10, 7), date(2026, 3, 1))
    with pytest.raises(ValidationError, match="`to` is not after `from`"):
        BaselineSpec.model_validate({"id": "b", "indicator": "i", "from": "-10d", "to": "-20d"})
    with pytest.raises(ValidationError):
        BaselineSpec.model_validate({"id": "b", "indicator": "i", "from": "last year", "to": "-1d"})
    with pytest.raises(ValidationError, match="no indicator 'nope'"):
        EnergyFile.model_validate(
            {"baselines": [{"id": "b", "indicator": "nope", "from": "-9d", "to": "-1d"}]}
        )
