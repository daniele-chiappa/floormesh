"""Assignments in a view (ADR-0041): planners assign people of the registry to what the
view shows, for a shift or from one time to another; other systems write theirs by
their own ids; the history is read with `persons:full`."""

import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from floormesh.connectors.base import AssignmentEntry
from floormesh.core.events import (
    AssignmentChanged,
    AssignmentCreated,
    AssignmentEnded,
    AssignmentEvent,
)
from floormesh.storage.tables import AuditEntry
from tests.api.conftest import Api, AppFactory
from tests.api.test_tokens import bearer, new_token
from tests.api.test_ws_api import runtime_of

ROOT = Path(__file__).resolve().parents[3] / "examples"
DEMO = ROOT / "sites" / "demo-plant"
URL = "/api/views/production/assignments"
CHIARA = {"person_external_id": "HR-0021", "target": {"id": "wb-a1"}}
MORNING = {"shift": "morning", "date": "2026-10-05"}


@pytest.fixture
async def plant(running_app: AppFactory) -> AsyncIterator[Api]:
    """The demo, its registry and its shifts (Europe/Rome), as `planner`."""
    settings = {
        "demo_site_dir": DEMO,
        "widgets_dir": ROOT / "widgets",
        "shifts_file": DEMO / "shifts.yaml",
    }
    async with running_app(**settings) as api:
        await api.as_user("planner")
        yield api


async def put(api: Api, url: str, body: dict[str, Any], etag: str | None = None) -> Any:
    headers = {"X-FloorMesh-Request": "1"} | ({"If-Match": etag} if etag else {})
    return await api.client.put(url, json=body, headers=headers)


async def test_a_planner_assigns_a_person_to_a_bench_for_a_shift(plant: Api) -> None:
    made = await plant.post(URL, CHIARA | MORNING)
    assert made.status_code == 201, made.text
    assert made.headers["etag"] == '"1"'
    chiara = made.json()
    assert {k: chiara[k] for k in ("person_name", "target", "shift", "date", "start", "end")} == {
        "person_name": "Chiara Esposito",
        "target": {"kind": "entity", "id": "wb-a1"},
        "shift": "morning",
        "date": "2026-10-05",
        "start": "2026-10-05T04:00:00Z",  # 06:00 in Rome
        "end": "2026-10-05T12:00:00Z",
    }
    assert (chiara["source"], chiara["updated_by"]) == ("manual", "Planner")

    listed = (await plant.get(f"{URL}?from=2026-10-05T00:00:00Z&to=2026-10-06T00:00:00Z")).json()
    assert ([a["id"] for a in listed["assignments"]], listed["can_edit"]) == ([chiara["id"]], True)
    later = (await plant.get(f"{URL}?from=2026-10-05T12:00:00Z&to=2026-10-06T00:00:00Z")).json()
    assert later["assignments"] == []
    by_bench = await plant.get(f"{URL}?from=2026-10-05T00:00:00Z&target=wb-a2")
    assert by_bench.json()["assignments"] == []

    one = f"{URL}/{chiara['id']}"
    night = await put(plant, one, CHIARA | {"shift": "night", "date": "2026-10-05"}, '"1"')
    assert (night.status_code, night.headers["etag"]) == (200, '"2"')
    assert (night.json()["start"], night.json()["end"]) == (
        "2026-10-05T20:00:00Z",
        "2026-10-06T04:00:00Z",  # into the next day
    )
    assert (await put(plant, one, CHIARA | MORNING, '"1"')).status_code == 412
    same = await put(plant, one, CHIARA | {"shift": "night", "date": "2026-10-05"}, '"2"')
    assert same.json()["revision"] == 2  # nothing new

    stale = await plant.client.delete(one, headers={"X-FloorMesh-Request": "1", "If-Match": '"1"'})
    assert stale.status_code == 412
    assert (await plant.delete(one)).status_code == 204
    assert (await plant.get(one)).status_code == 404


async def test_what_cannot_be_assigned_is_told(plant: Api) -> None:
    async def refused(body: dict[str, Any]) -> str:
        response = await plant.post(URL, body)
        assert response.status_code == 422, response.text
        detail = response.json()["detail"]
        return detail if isinstance(detail, str) else detail[0]["msg"]

    assert await refused(CHIARA | {"shift": "evening", "date": "2026-10-05"}) == (
        "no shift 'evening' on 2026-10-05 in the calendar 'plant' "
        "(its shifts: morning, afternoon, night)"
    )
    assert await refused(CHIARA | {"target": {"id": "agv-01"}} | MORNING) == (
        "the view shows no entity 'agv-01'"
    )
    inactive = {"person_external_id": "HR-0045", "target": {"id": "wb-a1"}} | MORNING
    assert await refused(inactive) == "Carla Testa is not active in the registry"
    assert await refused(
        {"person_external_id": "HR-9999", "target": {"id": "wb-a1"}} | MORNING
    ) == ("no one in the registry has the external_id 'HR-9999'")
    assert "give a shift and its date, or a start" in await refused(CHIARA)
    interval = {"start": "2026-10-05T08:00:00Z", "end": "2026-10-05T07:00:00Z"}
    assert "the end must come after the start" in await refused(CHIARA | interval)


async def test_a_place_is_assigned_from_one_time_to_another(plant: Api) -> None:
    body = {
        "person_external_id": "HR-0029",
        "target": {"kind": "place", "id": "assembly"},
        "start": "2026-10-05T04:00:00Z",
    }
    made = await plant.post(URL, body)
    assert made.status_code == 201, made.text
    assert (made.json()["end"], made.json()["shift"]) == (None, None)  # until further notice
    weeks = await plant.get(f"{URL}?from=2026-11-01T00:00:00Z&to=2026-11-02T00:00:00Z")
    assert [a["person_name"] for a in weeks.json()["assignments"]] == ["Roberto Gallo"]
    # Another view does not show the place: its assignments are not there.
    other = await plant.get(f"/api/views/logistics-agv/assignments/{made.json()['id']}")
    assert other.status_code == 404


async def test_people_s_changes_are_audited_by_ids_and_the_plans_of_systems_are_not(
    plant: Api, sessions: async_sessionmaker[AsyncSession]
) -> None:
    made = (await plant.post(URL, CHIARA | MORNING)).json()
    one = f"{URL}/{made['id']}"
    await put(plant, one, CHIARA | {"shift": "night", "date": "2026-10-05"}, '"1"')
    await put(plant, one, CHIARA | {"shift": "night", "date": "2026-10-05"}, '"2"')  # the same
    assert (await plant.delete(one)).status_code == 204
    planner = (await plant.get("/api/auth/me")).json()["id"]
    runtime = runtime_of(plant)
    assert runtime.assignments is not None
    pushed = await runtime.assignments.push(
        "mes", [AssignmentEntry(external_id="A-1", fields=CHIARA | MORNING)]
    )
    assert pushed == []

    async with sessions() as session:
        entries = (
            await session.scalars(
                select(AuditEntry)
                .where(AuditEntry.action.startswith("assignment."))
                .order_by(AuditEntry.id)
            )
        ).all()
    assert [(e.action, e.resource_id, e.details, str(e.actor_id)) for e in entries] == [
        (f"assignment.{change}", made["id"],
         {"view": "production", "revision": revision, "source": "manual"}, planner)
        for change, revision in (("created", 1), ("changed", 2), ("ended", 3))
    ]  # fmt: skip


async def test_another_system_writes_its_assignments_by_its_own_ids(plant: Api) -> None:
    created = await new_token(
        plant, name="MES", includes_all=True, permissions=["assignments:edit"]
    )
    url = f"{URL}/external/mes/A-77"

    async def mes(body: dict[str, Any], etag: str | None = None, to: str = url) -> Any:
        headers = bearer(created["secret"]) | ({"If-Match": etag} if etag else {})
        return await plant.client.put(to, json=body, headers=headers)

    made = await mes(CHIARA | MORNING)
    assert made.status_code == 201, made.text
    assert (made.json()["source"], made.json()["external_id"]) == ("mes", "A-77")
    assert made.json()["updated_by"] == "MES"  # the token's account
    assert (await mes(CHIARA | MORNING)).json()["revision"] == 1  # said again
    moved = await mes(CHIARA | {"target": {"id": "wb-a2"}} | MORNING)
    assert (moved.status_code, moved.json()["revision"]) == (200, 2)
    assert (await mes(CHIARA | MORNING, '"1"')).status_code == 412
    assert (await mes(CHIARA | MORNING, '"1"', f"{URL}/external/mes/A-78")).status_code == 412
    assert (await mes(CHIARA | MORNING | {"source": "erp"})).status_code == 422
    await plant.as_user("planner")  # making a token signed the administrator out
    clash = await plant.post(URL, CHIARA | MORNING | {"source": "mes", "external_id": "A-77"})
    assert clash.status_code == 409

    reader = await new_token(plant, name="HR", includes_all=True, permissions=["people:manage"])
    listed = await plant.client.get(
        f"{URL}?from=2026-10-05T00:00:00Z", headers=bearer(reader["secret"])
    )
    assert (listed.status_code, listed.json()["can_edit"]) == (200, False)
    writing = await plant.client.put(url, json=CHIARA | MORNING, headers=bearer(reader["secret"]))
    assert writing.status_code == 403


async def test_operators_neither_read_nor_write_assignments(plant: Api) -> None:
    await plant.as_user("operator")
    assert (await plant.get(URL)).status_code == 403
    assert (await plant.post(URL, CHIARA | MORNING)).status_code == 403


async def test_the_history_is_read_with_persons_full_and_goes_with_the_person(
    plant: Api,
) -> None:
    made = (await plant.post(URL, CHIARA | MORNING)).json()
    await put(plant, f"{URL}/{made['id']}", CHIARA | {"shift": "afternoon", "date": "2026-10-05"})
    assert (await plant.delete(f"{URL}/{made['id']}")).status_code == 204
    history = f"{URL}/{made['id']}/revisions"
    assert (await plant.get(history)).status_code == 403  # planners plan; history needs more

    await plant.as_user("admin")
    teams = {t["name"]: t for t in (await plant.get("/api/teams")).json()}
    planners = teams["Planners"]
    permissions = [*planners["permissions"], "persons:full"]
    assert (
        await plant.patch(f"/api/teams/{planners['id']}", {"permissions": permissions})
    ).status_code == 200
    await plant.as_user("planner")
    revisions = (await plant.get(history)).json()
    assert [(r["revision"], r["change"], r["shift"]) for r in revisions] == [
        (1, "created", "morning"),
        (2, "changed", "afternoon"),
        (3, "ended", "afternoon"),
    ]
    assert {r["by"] for r in revisions} == {"Planner"}

    # Removing the person from the registry removes their assignments and history.
    again = (await plant.post(URL, CHIARA | MORNING)).json()
    assert (await plant.delete(f"/api/people/{again['person']}")).status_code == 204
    assert (await plant.get(f"{URL}/{again['id']}")).status_code == 404
    assert (await plant.get(history)).status_code == 404


async def test_a_bench_shows_who_is_assigned_to_it_now_as_the_view_shows_people(
    plant: Api,
) -> None:
    runtime = runtime_of(plant)
    assert runtime.assigned is not None
    now = runtime.clock()
    hours = {
        "start": (now - timedelta(hours=1)).isoformat(),
        "end": (now + timedelta(hours=1)).isoformat(),
    }
    chiara = (await plant.post(URL, CHIARA | hours)).json()
    roberto = {"person_external_id": "HR-0029", "target": {"kind": "place", "id": "assembly"}}
    await plant.post(URL, roberto | hours)
    await runtime.assigned.refresh()

    bench = runtime.store.get("wb-a1")
    assert bench is not None
    assert bench.attributes["assigned"] == [chiara["person"]]  # the registry's id, kept apart
    places = {
        p["id"]: p for p in (await plant.get("/api/views/production/places")).json()["places"]
    }
    assigned = places["assembly"]["assigned"]
    assert len(assigned) == 1
    assert assigned[0].startswith("person-")  # the view shows people under pseudonyms
    assert places["machining"]["assigned"] == []

    assert (await plant.delete(f"{URL}/{chiara['id']}")).status_code == 204
    await runtime.assigned.refresh()
    bench = runtime.store.get("wb-a1")
    assert bench is not None
    assert "assigned" not in bench.attributes


async def test_planners_get_the_view_s_shifts_and_the_people_to_assign(plant: Api) -> None:
    shifts = (await plant.get(f"{URL}/shifts?date=2026-10-05")).json()
    assert [(s["id"], s["calendar"], s["start"]) for s in shifts["shifts"]] == [
        ("morning", "plant", "2026-10-05T04:00:00Z"),
        ("afternoon", "plant", "2026-10-05T12:00:00Z"),
        ("night", "plant", "2026-10-05T20:00:00Z"),
    ]
    # Each with its break, at the plant's time (summer time, two hours ahead); the
    # night's after midnight, the next day.
    assert [[(b["id"], b["start"], b["end"]) for b in s["stops"]] for s in shifts["shifts"]] == [
        [("break", "2026-10-05T08:00:00Z", "2026-10-05T08:15:00Z")],
        [("break", "2026-10-05T16:00:00Z", "2026-10-05T16:15:00Z")],
        [("break", "2026-10-06T00:00:00Z", "2026-10-06T00:15:00Z")],
    ]
    people = (await plant.get(f"{URL}/people?q=assembly")).json()
    names = [p["display_name"] for p in people["people"]]
    assert "Chiara Esposito" in names
    assert "Carla Testa" not in names  # inactive
    assert people["total"] == len(names)

    await plant.as_user("operator")
    assert (await plant.get(f"{URL}/people")).status_code == 403
    assert (await plant.get(f"{URL}/shifts")).status_code == 403


async def test_each_change_is_an_event_for_other_systems(plant: Api) -> None:
    runtime = runtime_of(plant)
    told = runtime.bus.subscribe(AssignmentCreated, AssignmentChanged, AssignmentEnded, name="t")
    made = (await plant.post(URL, CHIARA | MORNING)).json()
    one = f"{URL}/{made['id']}"
    await put(plant, one, CHIARA | MORNING, '"1"')  # the same: no event
    await put(plant, one, CHIARA | {"shift": "afternoon", "date": "2026-10-05"}, '"1"')
    assert (await plant.delete(one)).status_code == 204
    events = [e for e in told.drain() if isinstance(e, AssignmentEvent)]
    assert [(e.type, e.revision, e.shift) for e in events] == [
        ("assignment.created", 1, "morning"),
        ("assignment.changed", 2, "afternoon"),
        ("assignment.ended", 3, "afternoon"),
    ]
    created = events[0]
    assert isinstance(created, AssignmentCreated)
    assert (created.person_external_id, created.target, created.source, created.by) == (
        "HR-0021", "wb-a1", "manual", "Planner"
    )  # fmt: skip
    assert created.origin() == "manual"

    # Someone removed from the registry: their assignments end, and are told so.
    again = (await plant.post(URL, CHIARA | MORNING)).json()
    told.drain()
    assert (await plant.delete(f"/api/people/{again['person']}")).status_code == 204
    [ended] = told.drain()
    assert (ended.type, getattr(ended, "assignment", None)) == (
        "assignment.ended",
        uuid.UUID(again["id"]),
    )
