import { describe, expect, it } from 'vitest'

import type { LiveLocationState, WsMessage } from '@floormesh/contracts'
import { LocationBook } from '../locations'

function state(map: string, code: string, occupancy: LiveLocationState['occupancy']) {
  return {
    map,
    code,
    occupancy,
    items: [],
    attributes: {},
    updated_at: '2026-10-03T12:00:00Z',
    source: 'wms',
  } as LiveLocationState
}

describe('the locations’ state of a view (ADR-0040)', () => {
  it('takes the snapshot, then what changed and what was cleared, by map and code', () => {
    const book = new LocationBook()
    const snapshot = {
      type: 'snapshot',
      locations: [state('hall', 'A-1', 'full'), state('yard', 'A-1', 'empty')],
    } as unknown as WsMessage
    expect(book.apply(snapshot)).toBe(true)
    expect([book.get('hall', 'A-1')?.occupancy, book.get('yard', 'A-1')?.occupancy]).toEqual([
      'full',
      'empty',
    ])

    const changes = {
      type: 'locations',
      seq: 2,
      states: [state('hall', 'A-2', 'partial')],
      cleared: [{ map: 'yard', code: 'A-1' }],
    } as WsMessage
    expect(book.apply(changes)).toBe(true)
    expect(book.list().map((s) => `${s.map}/${s.code}`)).toEqual(['hall/A-1', 'hall/A-2'])
    expect(book.apply({ type: 'delta', seq: 3, entities: [] } as unknown as WsMessage)).toBe(false)
    expect(book.size).toBe(2)
  })
})
