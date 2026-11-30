"""A view's places over REST and GraphQL, and through its share links (ADR-0025)."""

from pathlib import Path

from floormesh.core.entity import EntityPatch, Position
from floormesh.core.places import PlaceTree
from floormesh.core.types import utc_now
from floormesh.core.zones import Zone
from floormesh.runtime import Runtime
from tests.api.conftest import AppFactory

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


def square(id: str, x0: float, x1: float, **fields: object) -> Zone:
    return Zone.model_validate(
        {
            "id": id,
            "floor": "A1",
            "type": "area",
            "shape": ((x0, x0), (x1, x0), (x1, x1), (x0, x1)),
            **fields,
        }
    )


async def test_the_places_of_a_view(running_app: AppFactory) -> None:
    async with running_app(demo_site_dir=DEMO) as api:
        runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
        zones = [
            *runtime.zones.zones,
            square("hall", 100, 200, level="department", name="Hall"),
            square("cell", 150, 160, level="work_centre", parent="hall"),
        ]
        runtime.zones.set_zones(zones)
        runtime.places = PlaceTree(zones)
        now = utc_now()
        runtime.ingestor.ingest(
            EntityPatch(
                id="agv-77",
                source="fleet",
                kind="agv",
                position=Position(x=155, y=155, floor="A1", ts_source=now, ts_received=now),
            )
        )
        await api.as_user("admin")
        view = {"id": "plant", "title": "Plant", "maps": ["demo-plant"], "visibility": "public"}
        assert (await api.post("/api/views", view)).status_code == 201
        rest = await api.get("/api/views/plant/places")
        query = 'query { view(slug: "plant") { places } }'
        graphql = await api.post("/graphql", {"query": query})
        token = (await api.post("/api/views/plant/shares", {"label": "wall"})).json()["token"]
        await api.logout()
        shared = await api.get(f"/api/share/{token}/places")
        unknown = await api.get("/api/views/plant/places")

    assert rest.status_code == 200, rest.text
    assert rest.json() == {
        "places": [
            {
                "id": "hall",
                "name": "Hall",
                "level": "department",
                "type": "area",
                "floor": "A1",
                "parent": None,
                "depth": 0,
                "entities": {"agv": 1},
                "people": None,  # a public view hides people
                "metrics": {},
                "shift": None,  # no calendar here
                "stop": None,
                "present": None,  # no time clock
                "assigned": None,  # nor who is assigned
                "energy": [],  # no meters
                "indicators": [],
            },
            {
                "id": "cell",
                "name": None,
                "level": "work_centre",
                "type": "area",
                "floor": "A1",
                "parent": "hall",
                "depth": 1,
                "entities": {"agv": 1},
                "people": None,
                "metrics": {},
                "shift": None,  # no calendar here
                "stop": None,
                "present": None,  # no time clock
                "assigned": None,  # nor who is assigned
                "energy": [],  # no meters
                "indicators": [],
            },
        ]
    }
    assert graphql.json()["data"]["view"]["places"] == rest.json()
    assert shared.json() == rest.json()
    assert unknown.status_code == 401
