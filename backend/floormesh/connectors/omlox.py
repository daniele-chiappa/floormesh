"""omlox hubs (ADR-0046): where trackables are, live, from a hub's WebSocket API.

[omlox](https://omlox.com) is an open standard for real-time locating systems. An omlox
hub merges several technologies (UWB, BLE, RFID, GPS...) and serves `Location` objects,
one per locating provider, associated with trackables.

The connector subscribes to the hub's WebSocket API (`/v2/ws/socket`) for
`location_updates`, and for `fence_events` when asked; reads the trackables
(`/v2/trackables`) for their names and kinds, at start and every `trackables_every`;
and turns each location into one patch per trackable (or one for the provider, when it
has none). The hub's token (`token`, a reference to a secret) goes in each subscription
(`params.access_token`, as the hub API asks) and as a bearer to its REST API. When the
connection drops, the instance starts again, waiting longer each time.

Frames: `crs: local` coordinates are the site's (the hub's zones placed so). WGS 84
(`EPSG:4326`, longitude and latitude) needs a `georeference`: where a point of the site
is on the earth, and which way the site's x axis points; a site is small enough for the
plane tangent to the WGS 84 ellipsoid there. Other CRS are refused, a message at a time.
A geographic `course` becomes the entity's heading. Fences: a trackable's `omlox_fences`
attribute lists the fences it is in, as the hub tells entries and exits.
"""

import asyncio
import json
import math
import re
from datetime import datetime, timedelta
from typing import Any, Final, Literal

import httpx
import websockets
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from floormesh.connectors.base import ConnectorConfig, ConnectorContext, InboundConnector
from floormesh.connectors.mapping import MappingError
from floormesh.core.entity import EntityPatch
from floormesh.core.geometry import Vec2
from floormesh.core.types import Duration, FloorId, Kind

WGS84_A: Final = 6_378_137.0
"""The WGS 84 ellipsoid's semi-major axis, metres."""
WGS84_E2: Final = (2 - 1 / 298.257223563) / 298.257223563
"""Its first eccentricity, squared (from its flattening, 1 / 298.257223563)."""

GEOGRAPHIC: Final = "EPSG:4326"
FENCES: Final = "omlox_fences"
"""The attribute listing the fences a trackable is in."""

_KIND: Final = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")


class OmloxPoint(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    type: str = "Point"
    coordinates: tuple[float, float] | tuple[float, float, float]


class OmloxLocation(BaseModel):
    """The fields of an omlox `Location` that FloorMesh reads."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    position: OmloxPoint
    source: str
    """Zone (or foreign zone) id of the provider that located it."""

    provider_type: str
    provider_id: str
    trackables: tuple[str, ...] = ()
    timestamp_generated: datetime | None = None
    crs: str = "local"
    floor: float | None = None
    accuracy: float | None = None
    course: float | None = None
    """Degrees, clockwise from north, in a geographic CRS."""

    properties: dict[str, Any] = Field(default_factory=dict)


class OmloxTrackable(BaseModel):
    """The fields of an omlox `Trackable` that FloorMesh reads."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    id: str
    name: str | None = None
    properties: dict[str, Any] = Field(default_factory=dict)


class OmloxFenceEvent(BaseModel):
    """The fields of an omlox `FenceEvent` that FloorMesh reads."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    fence_id: str
    event_type: Literal["region_entry", "region_exit"]
    provider_id: str | None = None
    trackable_id: str | None = None
    trackables: tuple[str, ...] = ()


class Georeference(ConnectorConfig):
    """Where the site is on the earth, for locations in WGS 84 (`EPSG:4326`)."""

    latitude: float = Field(ge=-85, le=85)
    longitude: float = Field(ge=-180, le=180)
    at: Vec2 = (0.0, 0.0)
    """Site coordinates of that point, metres."""

    bearing: float = 90.0
    """Compass bearing of the site's x axis, degrees clockwise from north (90: east)."""


class OmloxConfig(ConnectorConfig):
    hub_url: str
    """Base URL of the hub, e.g. `https://hub.example.com`."""

    token: SecretStr | None = None
    """The hub's access token: a reference to a secret (`env:…`, `file:…`)."""

    kind: Kind = "tag"
    kind_property: str = "kind"
    """A trackable's property naming its FloorMesh kind (`forklift`); without it, `kind`."""

    floors: dict[str, FloorId] = Field(default_factory=dict)
    """omlox floor number (as text) → FloorMesh floor."""

    default_floor: FloorId | None = None
    georeference: Georeference | None = None
    """For hubs that locate in WGS 84."""

    fences: bool = False
    """Also follow the hub's `fence_events`: `omlox_fences` on the trackables."""

    trackables_every: Duration = timedelta(minutes=5)
    timeout: float = Field(default=10.0, gt=0)
    """Seconds to connect, and for a request to the REST API."""

    @field_validator("hub_url")
    @classmethod
    def _http(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("hub_url starts with http:// or https://")
        return value.rstrip("/")

    @property
    def socket_url(self) -> str:
        return "ws" + self.hub_url.removeprefix("http") + "/v2/ws/socket"


def _ecef(longitude: float, latitude: float) -> tuple[float, float, float]:
    """A point of the WGS 84 ellipsoid in earth-centred, earth-fixed coordinates, metres."""
    lon, lat = math.radians(longitude), math.radians(latitude)
    n = WGS84_A / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
    return (
        n * math.cos(lat) * math.cos(lon),
        n * math.cos(lat) * math.sin(lon),
        n * (1 - WGS84_E2) * math.sin(lat),
    )


def site_point(longitude: float, latitude: float, where: Georeference) -> tuple[float, float]:
    """A WGS 84 point in the site frame, on the plane tangent to the ellipsoid at the
    georeference (a sphere's radius put points 28 cm off at 100 m, at 45°)."""
    x, y, z = _ecef(longitude, latitude)
    x0, y0, z0 = _ecef(where.longitude, where.latitude)
    dx, dy, dz = x - x0, y - y0, z - z0
    lon, lat = math.radians(where.longitude), math.radians(where.latitude)
    east = -math.sin(lon) * dx + math.cos(lon) * dy
    north = -math.sin(lat) * (math.cos(lon) * dx + math.sin(lon) * dy) + math.cos(lat) * dz
    bearing = math.radians(where.bearing)
    ux, uy = math.sin(bearing), math.cos(bearing)  # the site's x axis, east and north
    x0, y0 = where.at
    return x0 + east * ux + north * uy, y0 - east * uy + north * ux


def location_to_patches(
    location: OmloxLocation,
    config: OmloxConfig,
    source: str,
    trackables: dict[str, OmloxTrackable] | None = None,
) -> list[EntityPatch]:
    """One patch per trackable, or one for the provider when there is none."""
    floor = config.floors.get(f"{location.floor:g}") if location.floor is not None else None
    floor = floor or config.default_floor
    if floor is None:
        raise MappingError(f"no FloorMesh floor for omlox floor {location.floor!r}")
    x, y, *rest = location.position.coordinates
    theta: float | None = None
    if location.crs == GEOGRAPHIC:
        if config.georeference is None:
            raise MappingError(f"crs {GEOGRAPHIC} needs the instance's georeference")
        x, y = site_point(x, y, config.georeference)
        if location.course is not None:
            yaw = math.radians(config.georeference.bearing - location.course)
            theta = math.atan2(math.sin(yaw), math.cos(yaw))
    elif location.crs != "local":
        raise MappingError(f"crs {location.crs!r} is not supported (local or {GEOGRAPHIC})")
    if location.timestamp_generated is None:
        raise MappingError("the location has no timestamp_generated")
    position: dict[str, Any] = {
        "x": x,
        "y": y,
        "z": rest[0] if rest and location.crs == "local" else 0.0,
        "floor": floor,
        "ts_source": location.timestamp_generated,
    }
    if theta is not None:
        position["theta"] = theta
    common: dict[str, Any] = {
        "provider_type": location.provider_type,
        "provider_id": location.provider_id,
        "accuracy": location.accuracy,
    }
    if not location.trackables:
        return [_patch(f"provider:{location.provider_id}", config.kind, position, common, source)]
    patches = []
    for trackable_id in location.trackables:
        known = (trackables or {}).get(trackable_id)
        attributes = dict(common)
        kind = config.kind
        if known is not None:
            if known.name:
                attributes["name"] = known.name
            named = known.properties.get(config.kind_property)
            if isinstance(named, str) and _KIND.match(named):
                kind = named
        patches.append(_patch(f"trackable:{trackable_id}", kind, position, attributes, source))
    return patches


def _patch(
    entity_id: str, kind: str, position: dict[str, Any], attributes: dict[str, Any], source: str
) -> EntityPatch:
    return EntityPatch.model_validate(
        {
            "id": entity_id,
            "source": source,
            "kind": kind,
            "position": position,
            "attributes": attributes,
        }
    )


def http_client(timeout: float) -> httpx.AsyncClient:
    """The REST client of an instance (tests give their own)."""
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


async def read_trackables(config: OmloxConfig) -> dict[str, OmloxTrackable]:
    """The hub's trackables, by id."""
    headers = {"Accept": "application/json"}
    if config.token is not None:
        headers["Authorization"] = f"Bearer {config.token.get_secret_value()}"
    async with http_client(config.timeout) as client:
        response = await client.get(f"{config.hub_url}/v2/trackables", headers=headers)
    if response.status_code != 200:
        raise ConnectionError(f"the hub answered {response.status_code} for its trackables")
    found = [OmloxTrackable.model_validate(t) for t in response.json()]
    return {t.id: t for t in found}


class OmloxConnector(InboundConnector[OmloxConfig]):
    """Locations of an omlox hub, as entities (ADR-0046)."""

    config_model = OmloxConfig

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.trackables: dict[str, OmloxTrackable] = {}
        self._fences: dict[str, set[str]] = {}

    @classmethod
    async def probe(
        cls, config: OmloxConfig, context: ConnectorContext | None = None
    ) -> str | None:
        del context
        found = await read_trackables(config)
        return f"{config.hub_url}: {len(found)} trackable(s)"

    async def run(self) -> None:
        try:
            self.trackables = await read_trackables(self.config)
        except (httpx.HTTPError, ConnectionError, ValidationError, ValueError) as error:
            self.log.warning("the hub's trackables could not be read", error=str(error))
        refresh = asyncio.create_task(self._refresh(), name=f"omlox:{self.id}:trackables")
        headers = {}
        if self.config.token is not None:
            headers["Authorization"] = f"Bearer {self.config.token.get_secret_value()}"
        try:
            async with websockets.connect(
                self.config.socket_url,
                additional_headers=headers,
                open_timeout=self.config.timeout,
                max_size=None,
            ) as socket:
                topics = ["location_updates"] + (["fence_events"] if self.config.fences else [])
                for topic in topics:
                    await socket.send(json.dumps(self._subscription(topic)))
                self.health.connected()
                async for raw in socket:
                    self.handle(json.loads(raw))
        finally:
            refresh.cancel()
        raise ConnectionError("the hub closed the connection")

    def _subscription(self, topic: str) -> dict[str, Any]:
        message: dict[str, Any] = {"event": "subscribe", "topic": topic}
        if self.config.token is not None:
            message["params"] = {"access_token": self.config.token.get_secret_value()}
        return message

    async def _refresh(self) -> None:
        while True:
            await asyncio.sleep(self.config.trackables_every.total_seconds())
            try:
                self.trackables = await read_trackables(self.config)
            except (httpx.HTTPError, ConnectionError, ValidationError, ValueError) as error:
                self.log.warning("the hub's trackables could not be read", error=str(error))

    def handle(self, message: dict[str, Any]) -> None:
        """One message of the hub's WebSocket."""
        event = message.get("event")
        if event == "error":
            code, description = message.get("code"), message.get("description")
            raise ConnectionError(f"the hub refused: {description or 'an error'} ({code})")
        if event == "subscribed":
            self.log.info("subscribed", topic=message.get("topic"))
            return
        if event != "message":
            return
        payload = message.get("payload")
        items = payload if isinstance(payload, list) else [payload]
        topic = message.get("topic")
        for item in items:
            if topic == "location_updates":
                self._location(item)
            elif topic == "fence_events":
                self._fence(item)

    def _location(self, item: Any) -> None:
        try:
            location = OmloxLocation.model_validate(item)
            patches = location_to_patches(location, self.config, self.id, self.trackables)
        except (ValidationError, MappingError) as error:
            reason = str(error).splitlines()[0]
            self.health.message(rejected=True, reason=reason)
            self.log.debug("location refused", reason=reason)
            return
        for patch in patches:
            inside = self._fences.get(patch.id)
            if inside is not None:  # told before it was first located
                attributes = {**(patch.attributes or {}), FENCES: sorted(inside)}
                patch = patch.model_copy(update={"attributes": attributes})
            self.emit(patch)

    def _fence(self, item: Any) -> None:
        try:
            event = OmloxFenceEvent.model_validate(item)
        except ValidationError as error:
            self.health.message(rejected=True, reason=str(error).splitlines()[0])
            return
        ids = [f"trackable:{t}" for t in (*event.trackables, event.trackable_id) if t]
        if not ids and event.provider_id:
            ids = [f"provider:{event.provider_id}"]
        for entity_id in ids:
            inside = self._fences.setdefault(entity_id, set())
            if event.event_type == "region_entry":
                inside.add(event.fence_id)
            else:
                inside.discard(event.fence_id)
            if self.context.ingestor.store.get(entity_id) is None:
                continue  # not located yet: its first location will say it
            self.emit(self.patch(entity_id, attributes={FENCES: sorted(inside)}))
