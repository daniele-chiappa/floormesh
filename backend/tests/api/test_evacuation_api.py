"""Evacuations through the API (ADR-0028): who may call one, the roll call."""

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from floormesh.core.entity import EntityPatch
from floormesh.core.events import AttendanceClockIn, EvacuationStarted
from floormesh.core.types import utc_now
from floormesh.runtime import Runtime
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.support import pos

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"
URL = "/api/views/logistics-agv/evacuation"


async def test_calling_and_ending_an_evacuation(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        heard = runtime.bus.subscribe(EvacuationStarted, name="test")
        await api.as_user("viewer")
        before = (await api.get(URL)).json()
        refused = await api.post(URL, {"note": "drill"})
        await api.as_user("operator")
        called = await api.post(URL, {"note": "drill"})
        again = await api.post(URL, {})
        await api.as_user("viewer")
        seen = (await api.get(URL)).json()
        await api.as_user("operator")
        ended = await api.delete(URL)

    assert (before["active"], before["can_call"]) == (False, False)
    assert refused.status_code == 403
    assert "evacuation:call" in refused.json()["detail"]
    assert called.status_code == 200, called.text
    body = called.json()
    assert (body["active"], body["started_by"], body["note"], body["can_call"]) == (
        True,
        "Operator",
        "drill",
        True,
    )
    assert body["roll_call"][0] == {
        "place": "all",
        "name": None,
        "level": None,
        "present": 0,
        "arrived": 0,
        "missing": 0,
    }
    assert again.status_code == 409
    assert (seen["active"], seen["people"]) == (True, None)
    assert (ended.status_code, ended.json()["active"]) == (200, False)
    assert [e.type for e in heard.drain()] == ["evacuation.started"]


async def control_room(api: Api) -> str:
    """A view showing people as they are to the team that runs evacuations."""
    await api.as_user("admin")
    created = await api.post(
        "/api/views",
        {"id": "control", "title": "Control", "maps": ["demo-plant"],
         "privacy": {"persons": "full"}, "visibility": "workspace"},
    )  # fmt: skip
    view_id: str = created.json()["id"]
    users = {u["username"]: u for u in (await api.get("/api/users")).json()}
    team = (
        await api.post(
            "/api/teams",
            {
                "name": "Wardens",
                "access": "read",
                "permissions": ["persons:full", "evacuation:call"],
            },
        )
    ).json()
    await api.put(f"/api/teams/{team['id']}/members/{users['operator']['id']}")
    await api.put(f"/api/teams/{team['id']}/resources/view/{view_id}")
    return view_id


async def test_someone_not_inside_is_checked_out_of_the_roll_call(running_app: AppFactory) -> None:
    # A badge clocked in and never out, taken out by whoever runs the evacuation.
    url = "/api/views/control/evacuation"
    async with running_app(demo_site_dir=DEMO) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        runtime.ingestor.ingest(
            EntityPatch(id="TC-1", source="map", kind="time_clock", position=pos(5, 5))
        )
        clocked_in = utc_now() - timedelta(hours=2)
        runtime.attendance.restore(
            [AttendanceClockIn(ts=clocked_in, entity_id="TC-1", person="B-1", read_at="06:00")]
        )
        view_id = await control_room(api)
        await api.as_user("operator")
        called = (await api.post(url, {"note": "drill"})).json()
        unknown = await api.post(f"{url}/people/B-404/out")
        await api.as_user("viewer")
        refused = await api.post(f"{url}/people/B-1/out")
        await api.as_user("operator")
        out = await api.post(f"{url}/people/B-1/out")
        assert runtime.sessions is not None
        async with runtime.sessions() as session:
            entries = list(
                await session.scalars(
                    select(AuditEntry).where(AuditEntry.action == "attendance.checked_out")
                )
            )

    [person] = called["people"]
    assert (person["badge"], person["arrived"]) == ("B-1", False)
    assert person["clocked_in_at"].startswith(clocked_in.isoformat()[:19])
    assert unknown.status_code == 404
    assert refused.status_code in (403, 404)  # not one of the wardens
    assert out.status_code == 200, out.text
    assert (out.json()["people"], out.json()["roll_call"][0]["present"]) == ([], 0)
    assert runtime.attendance.present == {}
    [entry] = entries
    assert (entry.resource_id, entry.details["badge"]) == (view_id, "B-1")
