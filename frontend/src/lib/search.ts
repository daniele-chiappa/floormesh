/**
 * What a search shows on the map by itself (a host page's `floormesh:search`, ADR-0040):
 * the location whose code is the query, else the locations found, else those holding the
 * first article, else the first entity.
 */
import type { SearchHit, SearchResults } from '@floormesh/contracts'

export function hitsToShow(results: SearchResults): SearchHit[] {
  const of = (provider: SearchHit['provider']) =>
    results.hits.filter((hit) => hit.provider === provider)
  const wanted = results.query.trim().toLowerCase()
  const locations = of('locations')
  const exact = locations.find((hit) => hit.code?.toLowerCase() === wanted)
  if (exact) return [exact]
  if (locations.length) return locations
  const articles = of('articles')
  if (articles.length) return articles.filter((hit) => hit.label === articles[0]!.label)
  return of('entities').slice(0, 1)
}

/** Hits of storage locations, as the protocol and the engine name them. */
export function locationsOf(
  hits: readonly SearchHit[],
): { map: string; code: string; floor: string }[] {
  return hits.flatMap((hit) =>
    hit.map && hit.code && hit.floor ? [{ map: hit.map, code: hit.code, floor: hit.floor }] : [],
  )
}
