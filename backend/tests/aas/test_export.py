"""A view's entities as shells (ADR-0049): the hourly totals' days, as the site has them."""

from collections.abc import Collection
from datetime import UTC, datetime
from typing import cast

from floormesh.aas.export import Exported, ViewShells, id_short
from floormesh.core.entity import Position
from floormesh.live.protocol import LiveEntity
from floormesh.widgets.models import ResolvedWidget
from floormesh.widgets.totals import TotalRow


def entity(id: str) -> LiveEntity:
    now = datetime(2026, 10, 25, 22, tzinfo=UTC)
    return LiveEntity.model_construct(  # its widget is not read
        id=id,
        kind="meter",
        position=Position(x=1, y=2, floor="A1", ts_source=now, ts_received=now),
        status="ok",
        attributes={"energy": 10.5, "carrier": "electricity", "extra": {"a": 1}},
        tags=(),
        metrics={"power": 2.0, "hour": None},
        widget=cast("ResolvedWidget", None),
    )


async def test_days_are_the_site_s_and_unmeasured_periods_have_no_value() -> None:
    asked: list[tuple[datetime, datetime]] = []

    async def hourly(start: datetime, end: datetime, ids: Collection[str]) -> list[TotalRow]:
        return []

    async def daily(
        start: datetime, end: datetime, ids: Collection[str], zone: str
    ) -> list[TotalRow]:
        asked.append((start, end))
        # 25 October 2026 in Rome: clocks go back, the day has 25 hours (from 22:00 UTC
        # the day before).
        day = datetime(2026, 10, 24, 22, tzinfo=UTC)
        return [TotalRow("M-1", "energy", day, "meter", 50.0, 100, 25 * 3600.0)]

    shells = ViewShells(
        "plant",
        [Exported(entity("M-1"), ("energy", "carrier", "extra"), (("energy", "kWh"),))],
        now=datetime(2026, 10, 25, 23, 30, tzinfo=UTC),  # 26 October, 00:30 in Rome
        timezone="Europe/Rome",
        hourly=hourly,
        daily=daily,
    )
    totals = await shells.submodel("urn:floormesh:sm:plant:M-1:hourly-totals")
    operational = await shells.submodel("urn:floormesh:sm:plant:M-1:operational-data")

    assert totals is not None
    assert operational is not None
    [energy] = totals["submodelElements"]
    unit, hours, days = energy["value"]
    assert unit["value"] == "kWh"
    assert asked[0][0] == datetime(2026, 9, 25, 22, tzinfo=UTC)  # 31 days, Rome's midnight
    by_day = {d["value"][0]["value"]: d["value"][1:] for d in days["value"]}
    assert by_day["2026-10-25"] == [
        {"modelType": "Property", "idShort": "Value", "valueType": "xs:double", "value": "50.0"},
        {"modelType": "Property", "idShort": "Coverage", "valueType": "xs:double", "value": "1.0"},
    ]  # 25 hours measured of 25
    assert by_day["2026-10-26"] == []  # nothing yet: no value
    assert len(hours["value"]) == 24
    names = {e["idShort"]: e for e in operational["submodelElements"]}
    assert [a["idShort"] for a in names["Attributes"]["value"]] == ["energy", "carrier", "extra"]
    assert names["Attributes"]["value"][2]["value"] == '{"a":1}'
    assert [m["idShort"] for m in names["Metrics"]["value"]] == ["power"]  # none: left out
    assert await shells.submodel("urn:floormesh:sm:plant:M-2:operational-data") is None


def test_ids_short() -> None:
    assert (id_short("wb-m1"), id_short("2nd.floor"), id_short("ok_1")) == (
        "wb_m1",
        "E_2nd_floor",
        "ok_1",
    )


async def test_an_entity_that_produces_has_its_oee() -> None:
    now = datetime(2026, 10, 7, 10, 30, tzinfo=UTC)
    hour = datetime(2026, 10, 7, 9, tzinfo=UTC)
    day = datetime(2026, 10, 7, tzinfo=UTC)
    values = {"oee.planned": 3600, "oee.run": 2700, "oee.stop.jam": 600, "oee.stop": 300,
              "oee.ideal": 2160, "pieces": 36, "scrap": 2}  # fmt: skip

    async def hourly(start: datetime, end: datetime, ids: Collection[str]) -> list[TotalRow]:
        return [TotalRow("PR-1", t, hour, "machine", v, 0, 3600) for t, v in values.items()]

    async def daily(
        start: datetime, end: datetime, ids: Collection[str], zone: str
    ) -> list[TotalRow]:
        return [TotalRow("PR-1", t, day, "machine", v, 0, 86400) for t, v in values.items()]

    press = Exported(
        entity("PR-1"), (), (("pieces", None), ("scrap", None)), None, ("pieces", "scrap")
    )
    meter = Exported(entity("M-1"), (), (("energy", "kWh"),))
    shells = ViewShells(
        "plant", [press, meter], now=now, timezone="UTC", hourly=hourly, daily=daily
    )
    [shell] = [s for s in await shells.shells() if s["idShort"] == "PR_1"]
    ids = [r["keys"][0]["value"] for r in shell["submodels"]]
    oee = await shells.submodel("urn:floormesh:sm:plant:PR-1:oee")
    everything = {s["id"] for s in await shells.submodels()}

    assert ids[-1] == "urn:floormesh:sm:plant:PR-1:oee"
    assert "urn:floormesh:sm:plant:PR-1:oee" in everything
    assert "urn:floormesh:sm:plant:M-1:oee" not in everything  # a meter does not produce
    assert await shells.submodel("urn:floormesh:sm:plant:M-1:oee") is None
    assert oee is not None
    hours, days, reasons = oee["submodelElements"]
    nine = {e["idShort"]: e["value"] for e in hours["value"][-2]["value"]}
    assert nine["Start"] == "2026-10-07T09:00:00Z"
    assert (nine["Planned"], nine["Run"], nine["Stopped"], nine["Unaccounted"]) == (
        "3600.0", "2700.0", "900.0", "0.0",
    )  # fmt: skip
    assert (nine["Availability"], nine["Performance"], nine["Quality"]) == ("0.75", "0.8", "0.9444")
    assert nine["OEE"] == "0.5667"
    assert [e["idShort"] for e in hours["value"][-1]["value"]] == ["Start"]  # nothing yet
    assert {e["idShort"]: e["value"] for e in days["value"][-1]["value"]}["OEE"] == "0.5667"
    assert [(r["idShort"], r["value"]) for r in reasons["value"]] == [
        ("unspecified", "300.0"),
        ("jam", "600.0"),
    ]
