"""Search in a view (ADR-0040): what its viewers may look for, with the view's rights.

The view's spec says which providers it offers (`ViewSearch`):

- `entities`: the ids and names of the entities it shows, as it shows them: a person the
  view pseudonymizes is found by the pseudonym only, one it hides or counts not at all;
- `locations`: the codes of its floors' storage locations, by prefix;
- `articles`: the articles its floors' locations hold, from the items of their state, or
  from an HTTP integration that answers with the locations holding an article.

Each provider lists at most `limit` hits and says when it found more.
"""

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from pydantic import JsonValue

from floormesh.core.entity import Entity
from floormesh.core.locations import Location, LocationCode, LocationIndex, LocationState
from floormesh.core.model import ContractModel
from floormesh.core.types import FloorId, Identifier
from floormesh.integrations.models import IntegrationResult
from floormesh.live.view import LiveView
from floormesh.views.models import ArticleSearch
from floormesh.widgets.engine import WidgetEngine

type SearchProvider = Literal["locations", "entities", "articles"]

MAX_QUERY: Final = 64
DEFAULT_LIMIT: Final = 20
MAX_LIMIT: Final = 200

MIN_DESCRIPTION: Final = 3
"""Characters a query needs to be looked for inside articles' descriptions too."""

IntegrationCall = Callable[
    [str, Mapping[str, JsonValue], str | None, str], Awaitable[IntegrationResult]
]
"""`(integration, values, entity id, by)`: the integration's answer."""


class SearchHit(ContractModel):
    """Something found, and where to show it."""

    provider: SearchProvider
    label: str
    """What was found: a location's code, an entity's id, an article."""

    detail: str | None = None
    """What tells it apart: where a location is, an entity's name and kind, how much of an
    article a location holds."""

    map: Identifier | None = None
    floor: FloorId | None = None
    code: LocationCode | None = None
    """The location to show (`locations`, `articles`)."""

    entity: str | None = None
    """The entity to show (`entities`), by its id in the view."""


class SearchResults(ContractModel):
    query: str
    hits: tuple[SearchHit, ...]
    """By provider (locations, articles, entities), each at most `limit`."""

    more: tuple[SearchProvider, ...] = ()
    """Providers that found more than they list."""

    problems: tuple[str, ...] = ()
    """What could not be looked for, and why (an integration that did not answer)."""


@dataclass(slots=True)
class Found:
    """One provider's hits."""

    hits: list[SearchHit] = field(default_factory=list)
    more: bool = False
    problem: str | None = None

    def add(self, hit: SearchHit, limit: int) -> bool:
        """Keep the hit if there is room; whether to go on looking."""
        if len(self.hits) >= limit:
            self.more = True
            return False
        self.hits.append(hit)
        return True


def where(location: Location) -> str:
    """Where a location is, said briefly: `A · bay 3, level 2, slot 1`."""
    if location.bay is None:
        return location.source
    side = ", side B" if location.side == 2 else ""
    return (
        f"{location.source} · bay {location.bay}, level {location.level}, "
        f"slot {location.slot}{side}"
    )


def _located(view: LiveView, index: LocationIndex, map_slug: str, code: str) -> Location | None:
    location = index.get(map_slug, code)
    return location if location is not None and location.floor in view.floors else None


def _location_hit(provider: SearchProvider, location: Location, **fields: Any) -> SearchHit:
    return SearchHit(
        provider=provider,
        map=location.map,
        floor=location.floor,
        code=location.code,
        **fields,
    )


def find_locations(view: LiveView, index: LocationIndex, query: str, limit: int) -> Found:
    """The view's locations whose code starts with the query, in any case."""
    found = Found()
    for map_slug in view.spec.maps:
        for location in index.find(map_slug, prefix=query, limit=index.count(map_slug)).locations:
            if location.floor not in view.floors:
                continue
            hit = _location_hit("locations", location, label=location.code, detail=where(location))
            if not found.add(hit, limit):
                return found
    return found


def find_entities(
    view: LiveView,
    entities: Iterable[Entity],
    membership: Callable[[str], frozenset[str]],
    widgets: WidgetEngine,
    query: str,
    limit: int,
    placed: Callable[[Entity], Entity | None] | None = None,
) -> Found:
    """The entities the view shows whose id or name holds the query, as it shows them:
    the same id first, then those starting with it."""
    wanted = query.casefold()
    matches: list[tuple[int, str, SearchHit]] = []
    for entity in entities:
        container = placed(entity) if placed is not None and entity.position is None else None
        subject = view.shows(
            entity,
            membership((container or entity).id),
            widgets,
            container.position if container is not None else None,
        )
        if subject is None or subject.position is None:
            continue
        name = subject.attributes.get("name")
        name = name if isinstance(name, str) else None
        own = subject.id.casefold()
        if wanted not in own and (name is None or wanted not in name.casefold()):
            continue
        rank = 0 if own == wanted else 1 if own.startswith(wanted) else 2
        detail = " · ".join(p for p in (name, subject.kind, subject.status) if p)
        hit = SearchHit(
            provider="entities",
            label=subject.id,
            detail=detail,
            floor=subject.position.floor,
            entity=subject.id,
        )
        matches.append((rank, subject.id, hit))
    found = Found()
    for _, _, hit in sorted(matches, key=lambda m: m[:2]):
        if not found.add(hit, limit):
            break
    return found


def _amount(fields: Mapping[str, Any]) -> str | None:
    qty, unit, lot = fields.get("qty"), fields.get("unit"), fields.get("lot")
    parts = [
        str(fields["description"]) if fields.get("description") else None,
        f"{qty:g} {unit or ''}".strip() if isinstance(qty, int | float) else None,
        f"lot {lot}" if lot else None,
    ]
    return " · ".join(p for p in parts if p) or None


def find_articles(
    view: LiveView,
    index: LocationIndex,
    states: Callable[[str], Iterable[LocationState]],
    query: str,
    limit: int,
) -> Found:
    """The view's locations holding an article whose code starts with the query, or whose
    description holds it (from `MIN_DESCRIPTION` characters), from their state."""
    wanted = query.casefold()
    matches: list[tuple[str, str, SearchHit]] = []
    for map_slug in view.spec.maps:
        for state in states(map_slug):
            location = _located(view, index, map_slug, state.code)
            if location is None:
                continue
            for item in state.items:
                described = item.description is not None and len(wanted) >= MIN_DESCRIPTION
                if not item.article.casefold().startswith(wanted) and not (
                    described and wanted in (item.description or "").casefold()
                ):
                    continue
                detail = _amount(item.model_dump())
                hit = _location_hit("articles", location, label=item.article, detail=detail)
                matches.append((item.article, location.code, hit))
    found = Found()
    for _, _, hit in sorted(matches, key=lambda m: m[:2]):
        if not found.add(hit, limit):
            break
    return found


async def ask_for_articles(
    view: LiveView,
    index: LocationIndex,
    name: str,
    search: ArticleSearch,
    call: IntegrationCall | None,
    query: str,
    limit: int,
) -> Found:
    """The view's locations the integration `name` says hold the article asked for."""
    found = Found()
    if call is None:
        found.problem = "articles: integrations need a database"
        return found
    try:
        result = await call(name, {search.param: query}, None, f"search:{view.spec.id}")
    except Exception as error:  # an integration gone, or not callable
        found.problem = f"articles: the integration {name} cannot be called: {error}"
        return found
    if result.outcome not in ("ok", "cached"):
        reason = f": {result.error}" if result.error else ""
        outcome = result.outcome.replace("_", " ")
        found.problem = f"articles: the integration {name} {outcome}{reason}"
        return found
    answer = result.values.get(search.result)
    if not isinstance(answer, list):
        found.problem = f"articles: the integration {name} gave no list as {search.result}"
        return found
    for entry in answer:
        fields = {"code": entry} if isinstance(entry, str) else entry
        code = fields.get("code") if isinstance(fields, dict) else None
        if not isinstance(fields, dict) or not isinstance(code, str):
            continue
        said = fields.get("map")
        maps = (said,) if isinstance(said, str) and said in view.spec.maps else view.spec.maps
        location = next((loc for m in maps if (loc := _located(view, index, m, code))), None)
        if location is None:
            continue
        label = fields.get("article")
        hit = _location_hit(
            "articles",
            location,
            label=label if isinstance(label, str) and label else query,
            detail=_amount(fields),
        )
        if not found.add(hit, limit):
            break
    return found


def results(query: str, found: Mapping[SearchProvider, Found]) -> SearchResults:
    """The providers' hits together: locations, articles, then entities."""
    order: tuple[SearchProvider, ...] = ("locations", "articles", "entities")
    return SearchResults(
        query=query,
        hits=tuple(hit for p in order if p in found for hit in found[p].hits),
        more=tuple(p for p in order if p in found and found[p].more),
        problems=tuple(f.problem for p in order if (f := found.get(p)) and f.problem),
    )
