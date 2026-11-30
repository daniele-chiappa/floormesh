/** Search in a view (ADR-0040), for its viewers and its share links' visitors alike. */

import type { SearchResults } from '@floormesh/contracts'
import type { LiveTarget } from './live'
import { http } from './http'
import { targetBase } from './replay'

/** What the view's providers find for `query`, at most `limit` hits each. */
export function searchView(target: LiveTarget, query: string, limit = 20): Promise<SearchResults> {
  const { url, headers } = targetBase(target)
  const params = new URLSearchParams({ q: query, limit: String(limit) })
  return http.get<SearchResults>(`${url}/search?${params}`, headers)
}
