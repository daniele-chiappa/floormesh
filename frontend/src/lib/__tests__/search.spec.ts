import { describe, expect, it } from 'vitest'

import type { SearchHit, SearchResults } from '@floormesh/contracts'
import { hitsToShow, locationsOf } from '../search'

function hit(provider: SearchHit['provider'], label: string, code: string | null = label) {
  return {
    provider,
    label,
    detail: null,
    map: code ? 'hall' : null,
    floor: 'B1',
    code,
    entity: code ? null : label,
  } satisfies SearchHit
}

function results(query: string, ...hits: SearchHit[]): SearchResults {
  return { query, hits, more: [], problems: [] }
}

const shown = (r: SearchResults) => hitsToShow(r).map((h) => h.code ?? h.entity)

describe('what a search shows by itself', () => {
  it('shows the location whose code is the query, else the locations found', () => {
    const found = results('a-1', hit('locations', 'A-1'), hit('locations', 'A-10'))
    expect(shown(found)).toEqual(['A-1'])
    expect(shown({ ...found, query: 'A-' })).toEqual(['A-1', 'A-10'])
  })

  it('else the locations of the first article, else the first entity', () => {
    const articles = results(
      'sku',
      hit('articles', 'SKU-7', 'A-1'),
      hit('articles', 'SKU-70', 'A-2'),
      hit('articles', 'SKU-7', 'B-1'),
      hit('entities', 'agv-1', null),
    )
    expect(shown(articles)).toEqual(['A-1', 'B-1'])
    expect(
      shown(results('agv', hit('entities', 'agv-1', null), hit('entities', 'agv-2', null))),
    ).toEqual(['agv-1'])
    expect(hitsToShow(results('zz'))).toEqual([])
  })

  it('names the locations of hits', () => {
    expect(locationsOf([hit('articles', 'SKU-7', 'A-1'), hit('entities', 'agv-1', null)])).toEqual([
      { map: 'hall', code: 'A-1', floor: 'B1' },
    ])
  })
})
