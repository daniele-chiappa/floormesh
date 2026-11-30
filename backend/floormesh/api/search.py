"""Search in a view (ADR-0040), for its viewers and its share links' visitors alike."""

from typing import Annotated

from fastapi import Query

from floormesh.core.containment import anchor
from floormesh.live.access import Grant
from floormesh.live.search import (
    MAX_LIMIT,
    MAX_QUERY,
    Found,
    SearchProvider,
    SearchResults,
    ask_for_articles,
    find_articles,
    find_entities,
    find_locations,
    results,
)
from floormesh.runtime import Runtime

SearchQuery = Annotated[
    str, Query(alias="q", min_length=1, max_length=MAX_QUERY, description="What to look for")
]
SearchLimit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="Hits per provider at most")]


async def search(runtime: Runtime, grant: Grant, query: str, limit: int) -> SearchResults:
    """What the view's providers find for `query`, with the rights of the grant."""
    view = grant.view
    offered = view.spec.search
    query = query.strip()
    found: dict[SearchProvider, Found] = {}
    if not query:
        return results(query, found)
    if offered.locations:
        found["locations"] = find_locations(view, runtime.locations, query, limit)
    if offered.entities:
        store = runtime.store
        found["entities"] = find_entities(
            view,
            store.snapshot(),
            runtime.zones.membership,
            runtime.widget_engine,
            query,
            limit,
            placed=lambda entity: anchor(store, entity),
        )
    articles = offered.articles
    if articles is not None and articles.integration is not None:
        call = runtime.integration_call if runtime.integration_service is not None else None
        found["articles"] = await ask_for_articles(
            view, runtime.locations, articles.integration, articles, call, query, limit
        )
    elif articles is not None:
        states = runtime.location_states
        if states is None:
            found["articles"] = Found(problem="articles: their state needs a database")
        else:
            found["articles"] = find_articles(view, runtime.locations, states.states, query, limit)
    return results(query, found)
