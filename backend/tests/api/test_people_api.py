"""The registry of people (ADR-0041): kept by those with `people:manage`, one person at a
time, upserted by the personnel system's id, or imported from a CSV file."""

from typing import Any

from floormesh.core.entity import EntityPatch
from tests.api.conftest import Api, AppFactory
from tests.api.test_tokens import as_token, bearer, new_token
from tests.api.test_ws_api import runtime_of
from tests.people.test_demo_people import DEMO

ADA = {
    "display_name": "Ada Lovelace",
    "external_id": "E1",
    "badge": "B-1",
    "department": "Assembly",
}


async def make(api: Api, **fields: Any) -> dict[str, Any]:
    created = await api.post("/api/people", ADA | fields)
    assert created.status_code == 201, created.text
    assert created.headers["etag"] == '"1"'
    body: dict[str, Any] = created.json()
    return body


async def test_planners_keep_the_registry_and_no_one_else_reads_it(api: Api) -> None:
    await api.as_user("planner")
    assert (await api.get("/api/auth/me")).json()["can_manage_people"] is True
    ada = await make(api, attributes={"role": "lead", "certified": True})
    assert ada["active"] is True
    assert ada["entity"] is None
    listed = (await api.get("/api/people")).json()
    assert (listed["total"], [p["id"] for p in listed["people"]]) == (1, [ada["id"]])

    # Administrators too need a team with people:manage: the registry names people.
    for user in ("admin", "operator"):
        await api.as_user(user)
        assert (await api.get("/api/auth/me")).json()["can_manage_people"] is False
        assert (await api.get("/api/people")).status_code == 403
        assert (await api.get(f"/api/people/{ada['id']}")).status_code == 403
        assert (await api.post("/api/people", ADA | {"external_id": "E2"})).status_code == 403


async def test_people_are_found_by_name_badge_or_department(api: Api) -> None:
    await api.as_user("planner")
    await make(api)
    await make(api, display_name="bob", external_id="E2", badge="B-2", department="Paint")
    await make(api, display_name="Cy", external_id="E3", badge=None, active=False)

    async def names(query: str) -> list[str]:
        page = (await api.get(f"/api/people?{query}")).json()
        return [p["display_name"] for p in page["people"]]

    assert await names("") == ["Ada Lovelace", "bob", "Cy"]  # by name, whatever the case
    assert await names("q=b-2") == ["bob"]
    assert await names("q=assem") == ["Ada Lovelace", "Cy"]
    assert await names("active=false") == ["Cy"]
    assert await names("department=Paint") == ["bob"]
    page = (await api.get("/api/people?limit=1&offset=1")).json()
    assert (page["total"], [p["display_name"] for p in page["people"]]) == (3, ["bob"])


async def test_a_stale_revision_is_refused_and_a_badge_is_one_person_s(api: Api) -> None:
    await api.as_user("planner")
    ada = await make(api)
    bob = await make(api, display_name="Bob", external_id="E2", badge="B-2")
    url = f"/api/people/{ada['id']}"

    async def put(body: dict[str, Any], etag: str, person: str = url) -> Any:
        return await api.client.put(
            person, json=body, headers={"X-FloorMesh-Request": "1", "If-Match": etag}
        )

    changed = await put(ADA | {"department": "Paint"}, '"1"')
    assert (changed.status_code, changed.headers["etag"]) == (200, '"2"')
    assert (await put(ADA, '"1"')).status_code == 412
    again = await put(ADA | {"department": "Paint"}, '"2"')
    assert (again.status_code, again.json()["revision"]) == (200, 2)  # the same: no change

    taken = await put({"display_name": "Bob", "badge": "B-1"}, '"1"', f"/api/people/{bob['id']}")
    assert (taken.status_code, taken.json()["detail"]) == (409, "the badge 'B-1' is Ada Lovelace's")
    assert (
        await api.post("/api/people", {"display_name": "X", "external_id": "E1"})
    ).status_code == 409

    stale = await api.client.delete(url, headers={"X-FloorMesh-Request": "1", "If-Match": '"1"'})
    assert stale.status_code == 412
    assert (await api.delete(url)).status_code == 204
    assert (await api.get(url)).status_code == 404
    # Ada's badge is free again.
    assert (
        await put({"display_name": "Bob", "badge": "B-1"}, '"1"', f"/api/people/{bob['id']}")
    ).status_code == 200


async def test_the_personnel_system_upserts_people_by_its_own_id(api: Api) -> None:
    created = await new_token(api, name="HR", permissions=["people:manage"])
    url = "/api/people/external/HR-7"
    body = {"display_name": "Laura Villa", "badge": "B-4001", "department": "Quality"}

    async def put(write: dict[str, Any], etag: str | None = None, to: str = url) -> Any:
        headers = bearer(created["secret"]) | ({"If-Match": etag} if etag else {})
        return await api.client.put(to, json=write, headers=headers)

    made = await put(body)
    assert (made.status_code, made.json()["external_id"]) == (201, "HR-7")
    same = await put(body)
    assert (same.status_code, same.json()["revision"]) == (200, 1)  # said again: nothing new
    moved = await put(body | {"department": "Assembly"})
    assert (moved.status_code, moved.json()["revision"]) == (200, 2)
    assert (await put(body, '"1"')).status_code == 412
    absent = await put(body | {"badge": None}, '"1"', "/api/people/external/HR-8")
    assert absent.status_code == 412  # no one has that id now
    assert (await put(body | {"external_id": "HR-9"})).status_code == 422

    reader = (await new_token(api, name="Wallboard"))["secret"]
    assert (await as_token(api, reader, "PUT", url, json=body)).status_code == 403


async def test_a_csv_file_is_checked_then_imported_and_exported_again(api: Api) -> None:
    await api.as_user("planner")
    await make(api, external_id="E9", badge="B-9", display_name="Gone")
    text = (
        "external_id;display_name;badge;department;Birth date\n"
        "E1;Ada Lovelace;B-1;Assembly;1815-12-10\n"
        "E2;Bob;B-9;Paint;\n"  # Gone's badge, which they keep
        "E3;Cy;;Paint;\n"
    )
    trial = await api.send("POST", "/api/people/import?dry_run=true", text, "text/csv")
    assert trial.status_code == 200, trial.text
    report = trial.json()
    assert report == {
        "dry_run": True,
        "created": 2,
        "updated": 0,
        "unchanged": 0,
        "deactivated": 0,
        "rejected": 1,
        "problems": [{"line": 3, "external_id": "E2", "message": "badge 'B-9' is Gone's (E9)"}],
        "ignored_columns": ["Birth date"],
    }
    assert (await api.get("/api/people")).json()["total"] == 1  # a dry run

    done = await api.send("POST", "/api/people/import?deactivate_missing=true", text, "text/csv")
    assert done.json() == report | {"dry_run": False, "deactivated": 1}
    people = {p["external_id"]: p for p in (await api.get("/api/people")).json()["people"]}
    assert sorted(people) == ["E1", "E3", "E9"]
    assert people["E9"]["active"] is False
    assert (people["E1"]["badge"], people["E1"]["revision"]) == ("B-1", 1)

    exported = await api.get("/api/people/export")
    assert exported.headers["content-type"].startswith("text/csv")
    assert exported.text.splitlines() == [
        "external_id,display_name,badge,department,active",
        "E1,Ada Lovelace,B-1,Assembly,true",
        "E3,Cy,,Paint,true",
        "E9,Gone,B-9,Assembly,false",
    ]
    again = await api.send("POST", "/api/people/import", exported.text, "text/csv")
    assert again.json()["unchanged"] == 3

    await api.as_user("operator")
    assert (await api.send("POST", "/api/people/import", text, "text/csv")).status_code == 403
    assert (await api.get("/api/people/export")).status_code == 403


async def test_a_person_is_tracked_when_a_person_entity_has_their_badge(api: Api) -> None:
    await api.as_user("planner")
    ada = await make(api)
    runtime_of(api).ingestor.ingest(
        EntityPatch(id="op-7", source="rtls", kind="person", attributes={"badge": "B-1"})
    )
    runtime_of(api).ingestor.ingest(
        EntityPatch(id="tag-7", source="rtls", kind="asset", attributes={"badge": "B-1"})
    )
    assert (await api.get(f"/api/people/{ada['id']}")).json()["entity"] == "op-7"
    people = runtime_of(api).people
    assert people is not None
    assert people.name_of("B-1") == "Ada Lovelace"


async def test_the_demo_starts_with_its_registry(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        await api.as_user("planner")
        page = (await api.get("/api/people?limit=100")).json()
    assert page["total"] == 34
    inactive = [p["display_name"] for p in page["people"] if not p["active"]]
    assert inactive == ["Carla Testa"]
