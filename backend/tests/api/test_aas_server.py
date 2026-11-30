"""FloorMesh as a read-only AAS server per view (ADR-0049): its entities as shells."""

import json
from datetime import timedelta
from typing import Any

from floormesh.aas.repository import encode_id
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.widgets.totals import TotalRow
from tests.aas.conformance import check
from tests.aas.support import PDF, machine_package
from tests.api.conftest import AppFactory
from tests.api.test_energy_api import WIDGETS, put
from tests.api.test_places_api import DEMO

PACKAGE = "application/asset-administration-shell-package+xml"
BASE = "/api/views/plant/aas/v3"


def strict(document: Any) -> Any:
    """As a BaSyx client reads it: every object checked against the metamodel."""
    from basyx.aas.adapter.json import StrictAASFromJsonDecoder

    return json.loads(json.dumps(document), cls=StrictAASFromJsonDecoder)


async def test_a_view_s_entities_as_shells(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO, widgets_dir=WIDGETS) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        put(
            runtime,
            "wb-1",
            "workbench",
            12,
            asset_id="urn:example:asset:press-1",
            pieces=40,
            operator="badge-17",
        )
        put(runtime, "M-1", "meter", 13, carrier="electricity", energy=1200.5)
        put(runtime, "p-1", "person", 14)
        hour = utc_now().replace(minute=0, second=0, microsecond=0)
        await runtime.totals.sink.add(
            [TotalRow("M-1", "energy", hour - timedelta(hours=1), "meter", 2.5, 360, 1800.0)]
        )
        await api.as_user("admin")
        await api.client.post(
            "/api/aas/shells",
            content=machine_package(),
            headers={"X-FloorMesh-Request": "1", "content-type": PACKAGE},
        )
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "workspace"}
        assert (await api.post("/api/views", view)).status_code == 201

        wb = encode_id("urn:floormesh:aas:plant:wb-1")
        shells = await api.get(f"{BASE}/shells")
        page = await api.get(f"{BASE}/shells", params={"limit": 1})
        refs = await api.get(f"{BASE}/shells/{wb}/submodel-refs")
        operational = await api.get(
            f"{BASE}/submodels/{encode_id('urn:floormesh:sm:plant:M-1:operational-data')}"
        )
        values = await api.get(
            f"{BASE}/submodels/{encode_id('urn:floormesh:sm:plant:M-1:operational-data')}/$value"
        )
        totals = await api.get(
            f"{BASE}/submodels/{encode_id('urn:floormesh:sm:plant:M-1:hourly-totals')}/$value"
        )
        bench = await api.get(
            f"{BASE}/submodels/{encode_id('urn:floormesh:sm:plant:wb-1:operational-data')}/$value"
        )
        produced = await api.get(f"{BASE}/submodels/{encode_id('urn:floormesh:sm:plant:wb-1:oee')}")
        nameplate = encode_id("urn:example:submodel:press-1:nameplate")
        own = await api.get(f"{BASE}/submodels/{nameplate}")
        manual = await api.get(f"{BASE}/submodels/{nameplate}/submodel-elements/Manual/attachment")
        everything = await api.get(f"{BASE}/submodels")
        person = await api.get(f"{BASE}/shells/{encode_id('urn:floormesh:aas:plant:p-1')}")
        conformance = await check(api.client, f"http://test{BASE}")
        await api.as_user("viewer")
        as_viewer = await api.get(f"{BASE}/shells")
        await api.logout()
        anonymous = await api.get(f"{BASE}/shells")

    assert shells.status_code == 200, shells.text
    found = {s["id"]: s for s in shells.json()["result"]}
    assert sorted(found) == ["urn:floormesh:aas:plant:M-1", "urn:floormesh:aas:plant:wb-1"]
    assert found["urn:floormesh:aas:plant:wb-1"]["assetInformation"]["globalAssetId"] == (
        "urn:example:asset:press-1"
    )
    assert found["urn:floormesh:aas:plant:M-1"]["assetInformation"]["globalAssetId"] == (
        "urn:floormesh:asset:M-1"
    )
    for shell in found.values():
        strict(shell)
    assert len(page.json()["result"]) == 1
    assert page.json()["paging_metadata"]["cursor"]
    assert sorted(r["keys"][0]["value"] for r in refs.json()["result"]) == [
        "urn:example:submodel:press-1:nameplate",
        "urn:example:submodel:press-1:technical-data",
        "urn:floormesh:sm:plant:wb-1:hourly-totals",
        "urn:floormesh:sm:plant:wb-1:oee",
        "urn:floormesh:sm:plant:wb-1:operational-data",
    ]
    strict(produced.json())  # a workbench produces: its OEE (ADR-0055)
    assert produced.json()["semanticId"]["keys"][0]["value"] == "urn:floormesh:submodel:oee:1"
    strict(operational.json())
    assert operational.json()["semanticId"]["keys"][0]["value"] == (
        "urn:floormesh:submodel:operational-data:1"
    )
    assert values.json()["Kind"] == "meter"
    assert values.json()["Attributes"]["energy"] == 1200.5
    hours = totals.json()["energy"]["LastHours"]
    assert len(hours) == 24
    assert (hours[-2]["Value"], hours[-2]["Coverage"]) == (2.5, 0.5)
    assert "Value" not in hours[0]  # not measured: no value, not zero
    assert len(totals.json()["energy"]["LastDays"]) == 31
    assert bench.json()["Attributes"]["pieces"] == 40
    assert "operator" not in bench.json()["Attributes"]  # a person: never exported
    assert totals.json()["energy"]["Unit"] == "kWh"
    assert own.json()["idShort"] == "Nameplate"
    assert manual.content == PDF
    for submodel in everything.json()["result"]:
        strict(submodel)
    assert person.status_code == 404  # people are never exported
    assert conformance == []  # IDTA's test engines, on the read profiles
    assert as_viewer.status_code == 200
    assert anonymous.status_code == 401
