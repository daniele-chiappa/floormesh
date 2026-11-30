import { afterEach, describe, expect, it } from 'vitest'

import type { AlarmOccurrence, ReplayEvent, WsMessage } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import {
  AlarmBook,
  alarmsAt,
  compareAlarms,
  describeAlarm,
  isWaiting,
  SHELVE_FOR,
  shelveLabel,
  someWaiting,
} from '../alarms'
import { alarm } from './alarm-fixtures'

afterEach(() => setLocale('en', false))

const NOW = Date.parse('2026-09-29T08:00:00Z')

function snapshot(alarms: AlarmOccurrence[]): WsMessage {
  return {
    type: 'snapshot',
    protocol: 1,
    seq: 1,
    view: {} as never,
    entities: [],
    persons: null,
    links: [],
    alarms,
    locations: [],
  }
}

describe('a view’s alarms', () => {
  it('orders them most pressing first, waiting ones before the others', () => {
    const list = [
      alarm('low', { priority: 'low' }),
      alarm('taken', { acknowledged: true }),
      alarm('old', { raised_at: '2026-09-29T06:00:00Z', active: false }),
      alarm('urgent', { priority: 'urgent' }),
      alarm('high'),
    ].sort((a, b) => compareAlarms(a, b, NOW))
    expect(list.map((a) => a.id)).toEqual(['urgent', 'high', 'old', 'taken', 'low'])
  })

  it('takes the snapshot and the changes in, and tells which just started waiting', () => {
    const book = new AlarmBook()
    expect(book.apply(snapshot([alarm('a1')])).map((a) => a.id)).toEqual(['a1'])
    const fresh = book.apply({
      type: 'alarms',
      seq: 2,
      alarms: [alarm('a1', { acknowledged: true }), alarm('a2', { priority: 'urgent' })],
      gone: [],
    })
    expect(fresh.map((a) => a.id)).toEqual(['a2'])
    expect(book.waiting()).toEqual({ urgent: 1, high: 0, medium: 0, low: 0 })
    expect(book.of('wb-1').map((a) => a.id)).toEqual(['a2', 'a1'])
    book.apply({ type: 'alarms', seq: 3, alarms: [], gone: ['a2'] })
    expect(book.list().map((a) => a.id)).toEqual(['a1'])
    book.update(alarm('a1', { closed_at: '2026-09-29T08:01:00Z' }))
    expect(book.size).toBe(0)
  })

  it('says where an alarm stands', () => {
    const shelved = alarm('s', { shelved_until: '2026-09-29T09:00:00Z' })
    expect(isWaiting(shelved, NOW)).toBe(false)
    expect(describeAlarm(alarm('a'), NOW)).toBe('active, not acknowledged')
    expect(
      describeAlarm(
        alarm('b', { active: false, acknowledged: true, acknowledged_by: 'Operator' }),
        NOW,
      ),
    ).toBe('returned, acknowledged by Operator')
    expect(describeAlarm(alarm('c', { silenced_at: '2026-09-29T07:30:00Z' }), NOW)).toBe(
      'active, not acknowledged, sirens silenced',
    )
    expect(describeAlarm(shelved, NOW)).toMatch(/^active, not acknowledged, shelved until \S/)
    expect(describeAlarm(alarm('d', { assigned_to: 'Anna' }), NOW)).toBe(
      'active, not acknowledged, assigned to Anna',
    )
  })

  it('says where an alarm stands in Italian', () => {
    setLocale('it', false)
    expect(describeAlarm(alarm('a'), NOW)).toBe('attivo, non preso in carico')
    expect(
      describeAlarm(
        alarm('b', { active: false, acknowledged: true, acknowledged_by: 'Operator' }),
        NOW,
      ),
    ).toBe('rientrato, preso in carico da Operator')
    expect(
      describeAlarm(alarm('c', { silenced_at: '2026-09-29T07:30:00Z', assigned_to: 'Anna' }), NOW),
    ).toBe('attivo, non preso in carico, sirene silenziate, assegnato a Anna')
    const shelved = alarm('s', { shelved_until: '2026-09-29T09:00:00Z' })
    expect(describeAlarm(shelved, NOW)).toMatch(/^attivo, non preso in carico, sospeso fino alle /)
  })

  it('names how long an alarm may be shelved for', () => {
    expect(SHELVE_FOR.map((s) => shelveLabel(s.minutes))).toEqual([
      '15 minutes',
      '30 minutes',
      '1 hour',
      '4 hours',
      '8 hours',
    ])
    setLocale('it', false)
    expect(SHELVE_FOR.map((s) => shelveLabel(s.minutes))).toEqual([
      '15 minuti',
      '30 minuti',
      '1 ora',
      '4 ore',
      '8 ore',
    ])
  })

  it('knows when some alarm waits, as the alarm bar and the link to the alarms show', () => {
    expect(someWaiting([], NOW)).toBe(false)
    expect(someWaiting([alarm('a', { acknowledged: true })], NOW)).toBe(false)
    expect(someWaiting([alarm('s', { shelved_until: '2026-09-29T09:00:00Z' })], NOW)).toBe(false)
    expect(someWaiting([alarm('r', { active: false })], NOW)).toBe(false)
    expect(someWaiting([alarm('a', { acknowledged: true }), alarm('b')], NOW)).toBe(true)
  })

  it('rebuilds a replay’s alarms from its events', () => {
    const base = {
      occurrence: 'a1',
      rule: 'stuck',
      title: 'Stuck',
      priority: 'high',
      subject: 'agv-1',
    }
    const at = (s: number) => new Date(Date.parse('2026-09-29T07:00:00Z') + s * 1000).toISOString()
    const events: ReplayEvent[] = [
      {
        ts: at(0),
        type: 'alarm.raised',
        entity_id: 'agv-1',
        subject: 'a1',
        data: { ...base, active: true, acknowledged: false },
      },
      {
        ts: at(10),
        type: 'alarm.acknowledged',
        entity_id: 'agv-1',
        subject: 'a1',
        data: { ...base, active: true, acknowledged: true, actor: 'Operator', note: 'ok' },
      },
      {
        ts: at(20),
        type: 'alarm.closed',
        entity_id: 'agv-1',
        subject: 'a1',
        data: { ...base, active: false, acknowledged: true },
      },
    ]
    const t = (s: number) => Date.parse(at(s))
    expect(alarmsAt(events, t(5)).map((a) => [a.id, a.acknowledged])).toEqual([['a1', false]])
    const [taken] = alarmsAt(events, t(15))
    expect([taken?.acknowledged_by, taken?.note, taken?.raised_at]).toEqual([
      'Operator',
      'ok',
      at(0),
    ])
    expect(alarmsAt(events, t(25))).toEqual([])
  })
})
