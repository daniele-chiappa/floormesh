"""Doors of a published map become live entities, and go when the map loses them (ADR-0022)."""

from typing import Any

from floormesh.core.entity import EntityPatch
from floormesh.runtime import Runtime
from tests.api.conftest import Api
from tests.api.test_map_editing_api import put_sketch, sketch, wall
from tests.api.test_maps_api import make_map


def door(**properties: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[10, 0], [11, 0]]},
        "properties": {"layer": "openings", "generator": "door", "id": "d1", **properties},
    }


def runtime_of(api: Api) -> Runtime:
    runtime: Runtime = api.client._transport.app.state.runtime  # type: ignore[attr-defined]
    return runtime


async def test_a_published_door_is_an_entity_its_contact_opens(api: Api) -> None:
    await api.as_user("editor")
    await make_map(api, "hall")
    saved = await put_sketch(api, sketch(wall(), door(sources="contact:D1-CONTACT")))
    assert saved.status_code == 200, saved.text
    published = await api.post("/api/maps/hall/publish")
    assert published.status_code == 200, published.text
    runtime = runtime_of(api)

    entity = runtime.store.get("d1")
    assert entity is not None
    assert (entity.source, entity.kind, entity.status) == (
        "map",
        "door",
        "offline",
    )  # no contact yet

    runtime.ingestor.ingest(
        EntityPatch.model_validate(
            {
                "id": "D1-CONTACT",
                "source": "sim",
                "kind": "contact",
                "attributes": {"contact": "open"},
            }
        )
    )
    runtime.openings.step()
    opened = runtime.store.get("d1")
    assert opened is not None
    assert (opened.status, opened.attributes["openness"]) == ("open", 1)

    assert (await put_sketch(api, sketch(wall()))).status_code == 200
    assert (await api.post("/api/maps/hall/publish")).status_code == 200
    assert runtime.store.get("d1") is None  # gone with the map's door
