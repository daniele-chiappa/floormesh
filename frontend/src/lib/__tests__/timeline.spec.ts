import { afterEach, describe as suite, expect, it } from 'vitest'

import type { ReplayEvent } from '@floormesh/contracts'
import { setLocale } from '@/i18n'

import { describe, markersOf, parseAt, percentOf, severityOf, spanAround } from '../timeline'

function event(type: string, fields: Partial<ReplayEvent> = {}): ReplayEvent {
  return {
    ts: '2026-09-28T10:00:00Z',
    type,
    entity_id: 'agv-01',
    subject: null,
    data: {},
    ...fields,
  }
}

suite('timeline', () => {
  afterEach(() => setLocale('en', false))

  it('shows a stretch around an instant, never past now', () => {
    expect(spanAround(1_000, 200, 10_000)).toEqual({ since: 900, until: 1_100 })
    expect(spanAround(9_950, 200, 10_000)).toEqual({ since: 9_800, until: 10_000 })
    expect(percentOf(950, { since: 900, until: 1_100 })).toBe(25)
    expect(percentOf(0, { since: 900, until: 1_100 })).toBe(0) // before: at the start
  })

  it('tells events apart by what they mean', () => {
    const danger = event('zone.entered', {
      subject: 'press-area',
      data: { zone: { id: 'press-area', type: 'danger', name: 'Press area' } },
    })
    expect(severityOf(danger)).toBe('critical')
    expect(describe(danger)).toBe('agv-01 entered Press area')
    expect(severityOf(event('door.forced', { entity_id: 'bay-1' }))).toBe('critical')
    expect(describe(event('door.forced', { entity_id: 'bay-1' }))).toBe('bay-1 forced open')
    expect(severityOf(event('door.fault'))).toBe('warning')
    expect(severityOf(event('zone.entered', { data: { zone: { type: 'picking' } } }))).toBe('info')
    expect(describe(event('widget.event', { data: { rule: 'low-battery' } }))).toBe(
      'agv-01: low-battery',
    )
    expect(describe(event('connector.lost', { entity_id: null, data: { source: 'fleet' } }))).toBe(
      'fleet lost',
    )
  })

  it('tells badges at time clocks, naming people only as the view shows them', () => {
    const clockIn = event('attendance.clock_in', {
      entity_id: 'tc-1',
      data: { person: 'person-4f2a' },
    })
    expect(describe(clockIn)).toBe('person-4f2a clocked in at tc-1')
    expect(describe(event('attendance.clock_out', { entity_id: 'tc-1', data: {} }))).toBe(
      'someone clocked out at tc-1',
    )
    const rejected = event('attendance.rejected', {
      entity_id: 'tc-1',
      data: { person: 'badge-9', reason: 'expired' },
    })
    expect(severityOf(rejected)).toBe('warning')
    expect(describe(rejected)).toBe('badge-9 rejected at tc-1 (expired)')
    const expired = event('attendance.cleared', {
      entity_id: 'tc-1',
      data: { person: 'badge-3', reason: 'expired' },
    })
    expect(describe(expired)).toBe('badge-3 no longer counted in (no clock-out at tc-1)')
    const byHand = event('attendance.cleared', {
      entity_id: 'tc-1',
      data: { person: 'badge-3', reason: 'by_hand', by: 'Ada' },
    })
    expect(describe(byHand)).toBe('badge-3 checked out by Ada')
    const span = { since: Date.parse(clockIn.ts) - 1000, until: Date.parse(clockIn.ts) + 1000 }
    expect(markersOf([clockIn], span)).toHaveLength(1) // on the timeline, though only info
  })

  it('marks the notable events, those close together as one', () => {
    const since = Date.parse('2026-09-28T10:00:00Z')
    const span = { since, until: since + 200_000 }
    const at = (s: number) => new Date(since + s * 1000).toISOString()
    const markers = markersOf(
      [
        event('zone.exited', { ts: at(10) }), // not notable
        event('door.fault', { ts: at(50), entity_id: 'bay-1' }),
        event('door.forced', { ts: at(50.4), entity_id: 'bay-1' }), // with it: the worse shows
        event('door.forced', { ts: at(150), entity_id: 'gate-1' }),
      ],
      span,
    )
    expect(markers.map((m) => [m.left, m.severity, m.events.length])).toEqual([
      ['25%', 'critical', 2],
      ['75%', 'critical', 1],
    ])
    expect(markers[0]!.at).toBe(since + 50_000)
    expect(markers[0]!.label.split('\n')).toHaveLength(2)
  })

  it('reads an instant from the URL', () => {
    expect(parseAt('2026-09-28T10:00:00Z')).toBe(Date.parse('2026-09-28T10:00:00Z'))
    expect(parseAt('yesterday')).toBeNull()
    expect(parseAt(undefined)).toBeNull()
    expect(parseAt(['2026-09-28T10:00:00Z'])).toBeNull()
  })

  it('tells what happened to alarms, and marks it', () => {
    const alarm = { occurrence: 'a1', rule: 'stuck', title: 'An AGV stuck', subject: 'agv-01' }
    const raised = event('alarm.raised', {
      data: { ...alarm, priority: 'urgent', message: 'agv-01 stuck at the dock' },
    })
    const taken = event('alarm.acknowledged', {
      ts: '2026-09-28T10:00:30Z',
      data: { ...alarm, priority: 'urgent', actor: 'Operator', note: 'on my way' },
    })
    const place = event('alarm.raised', {
      entity_id: null,
      data: { ...alarm, subject: 'hall', priority: 'medium', message: null },
    })
    expect(describe(raised)).toBe('urgent alarm: agv-01 stuck at the dock (agv-01)')
    expect(describe(place)).toBe('medium alarm: An AGV stuck (hall)')
    expect(describe(taken)).toBe('An AGV stuck acknowledged by Operator: on my way')
    expect(
      describe(event('siren.fault', { data: { command: 'activate', reason: 'no answer' } })),
    ).toBe('agv-01 did not activate: no answer')
    expect([severityOf(raised), severityOf(place), severityOf(taken)]).toEqual([
      'critical',
      'warning',
      'info',
    ])
    const span = {
      since: Date.parse('2026-09-28T09:59:00Z'),
      until: Date.parse('2026-09-28T10:01:00Z'),
    }
    expect(markersOf([raised, taken], span).length).toBe(2) // even taking it in charge shows
  })

  it('tells events in Italian', () => {
    const since = Date.parse('2026-09-28T10:00:00Z')
    const span = { since: since - 60_000, until: since + 60_000 }
    const forced = Array.from({ length: 7 }, (_, i) =>
      event('door.forced', { entity_id: `gate-${i}` }),
    )
    const last = () => markersOf(forced, span)[0]!.label.split('\n').pop()
    expect(last()).toBe('and 2 more')

    setLocale('it', false)
    const alarm = { occurrence: 'a1', rule: 'stuck', title: 'AGV fermo', subject: 'agv-01' }
    const lines = [
      event('zone.entered', { data: { zone: { id: 'press', name: 'Area presse' } } }),
      event('zone.exited', { data: { zone: { id: 'press', name: 'Area presse' } } }),
      event('door.forced', { entity_id: 'bay-1' }),
      event('attendance.clock_in', { entity_id: 'tc-1', data: { person: 'badge-4' } }),
      event('attendance.clock_out', { entity_id: 'tc-1', data: {} }),
      event('attendance.rejected', {
        entity_id: 'tc-1',
        data: { person: 'b-9', reason: 'expired' },
      }),
      event('attendance.cleared', {
        entity_id: 'tc-1',
        data: { person: 'badge-3', reason: 'by_hand', by: 'Ada' },
      }),
      event('connector.lost', { entity_id: null, data: { source: 'fleet' } }),
      event('alarm.raised', { data: { ...alarm, priority: 'high', message: 'agv-01 fermo' } }),
      event('alarm.acknowledged', { data: { ...alarm, actor: 'Operatore', note: 'arrivo' } }),
      event('alarm.assigned', { data: { ...alarm, assignee: null } }),
      event('alarm.escalated', { data: { ...alarm, level: 2 } }),
      event('siren.fault', { data: { command: 'activate', reason: 'timed out' } }),
      event('siren.fault', { data: {} }),
    ].map(describe)
    expect(lines).toEqual([
      'agv-01 entra in Area presse',
      'agv-01 esce da Area presse',
      'bay-1: apertura forzata',
      "badge-4 timbra l'entrata a tc-1",
      "qualcuno timbra l'uscita a tc-1",
      'timbratura di b-9 rifiutata a tc-1 (expired)',
      'uscita di badge-3 segnata a mano da Ada',
      'fleet: connessione persa',
      'allarme di priorità alta: agv-01 fermo (agv-01)',
      'AGV fermo preso in carico da Operatore: arrivo',
      'AGV fermo assegnato a nessuno',
      'AGV fermo passato al livello 2',
      'agv-01 non ha eseguito «activate»: timed out',
      'agv-01 non ha risposto: nessuna risposta',
    ])
    expect(last()).toBe('e altri 2')
  })
})
