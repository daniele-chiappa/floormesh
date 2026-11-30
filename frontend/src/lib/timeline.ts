/**
 * The replay's timeline (ADR-0023): which stretch of the past it shows, where
 * its events sit on it, how they read in the interface's language.
 */

import type { ReplayEvent } from '@floormesh/contracts'
import { i18n } from '@/i18n'
import { formatTime } from '@/lib/format'

export const SPANS = [
  { label: '15 min', ms: 15 * 60_000 },
  { label: '1 h', ms: 60 * 60_000 },
  { label: '6 h', ms: 6 * 60 * 60_000 },
  { label: '24 h', ms: 24 * 60 * 60_000 },
] as const

export interface Span {
  since: number
  until: number
}

/** A stretch of `length` ms around `at`, ending at `now` at the latest. */
export function spanAround(at: number, length: number, now: number): Span {
  const until = Math.min(now, at + length / 2)
  return { since: until - length, until }
}

/** Where an instant sits on the span, 0 to 100 (%). */
export function percentOf(at: number, span: Span): number {
  const length = span.until - span.since
  if (length <= 0) return 100
  return Math.min(100, Math.max(0, ((at - span.since) / length) * 100))
}

export type Severity = 'critical' | 'warning' | 'info'

/** How much an event matters, for its marker's colour. */
export function severityOf(event: ReplayEvent): Severity {
  const data = event.data as { zone?: { type?: string }; priority?: string }
  switch (event.type) {
    case 'door.forced':
      return 'critical'
    case 'alarm.raised':
    case 'alarm.reactivated':
    case 'alarm.escalated':
      return data.priority === 'urgent' || data.priority === 'high' ? 'critical' : 'warning'
    case 'door.fault':
    case 'connector.lost':
    case 'attendance.rejected':
    case 'siren.fault':
      return 'warning'
    case 'zone.entered':
      return data.zone?.type === 'danger' ? 'critical' : 'info'
    default:
      return 'info'
  }
}

/** An alarm's priority as the interface names it; one newer than this client, as it is. */
function priorityName(priority: string): string {
  const { t, te } = i18n.global
  const key = `alarmBar.priorities.${priority}`
  return te(key) ? t(key) : priority
}

/** One line about an event: who, what, where. */
export function describe(event: ReplayEvent): string {
  const { t } = i18n.global
  const who = event.entity_id ?? ''
  const data = event.data as {
    zone?: { id?: string; name?: string | null }
    status?: string
    rule?: string
    source?: string
    person?: string
    reason?: string | null
    by?: string | null
    title?: string | null
    message?: string | null
    subject?: string
    priority?: string
    actor?: string | null
    note?: string | null
    level?: number
    assignee?: string | null
    command?: string
  }
  const alarm = data.title ?? data.rule ?? t('timeline.anAlarm')
  const by = data.actor ? ` ${t('timeline.by', { actor: data.actor })}` : ''
  const note = data.note ? `: ${data.note}` : ''
  // Views that hide people leave out who it was.
  const person = data.person ?? t('timeline.someone')
  const zone = data.zone?.name ?? data.zone?.id ?? event.subject ?? ''
  const subject = String(who || data.subject)
  const source = data.source ?? event.subject ?? t('timeline.aSource')
  switch (event.type) {
    case 'zone.entered':
      return t('timeline.entered', { who, zone })
    case 'zone.exited':
      return t('timeline.left', { who, zone })
    case 'door.opened':
      return t('timeline.door.opened', { who })
    case 'door.closed':
      return t('timeline.door.closed', { who })
    case 'door.forced':
      return t('timeline.door.forced', { who })
    case 'door.fault':
      return t('timeline.door.fault', { who })
    case 'attendance.clock_in':
      return t('timeline.clockIn', { person, who })
    case 'attendance.clock_out':
      return t('timeline.clockOut', { person, who })
    case 'attendance.rejected':
      return t('timeline.rejected', { person, who, why: data.reason ? ` (${data.reason})` : '' })
    case 'attendance.cleared':
      return data.reason === 'by_hand'
        ? t('timeline.checkedOut', {
            person,
            by: data.by ? ` ${t('timeline.by', { actor: data.by })}` : '',
          })
        : t('timeline.noLongerIn', { person, who })
    case 'connector.lost':
      return t('timeline.sourceLost', { source })
    case 'connector.restored':
      return t('timeline.sourceBack', { source })
    case 'widget.event':
      return `${who}: ${data.rule ?? event.subject ?? t('timeline.event')}`
    case 'alarm.raised': {
      const what = data.message ?? alarm
      return data.priority
        ? t('timeline.alarm.raised', { priority: priorityName(data.priority), what, subject })
        : t('timeline.alarm.raisedPlain', { what, subject })
    }
    case 'alarm.reactivated':
      return t('timeline.alarm.reactivated', { alarm, subject })
    case 'alarm.returned':
      return t('timeline.alarm.returned', { alarm, subject })
    case 'alarm.acknowledged':
      return t('timeline.alarm.acknowledged', { alarm, by, note })
    case 'alarm.shelved':
      return t('timeline.alarm.shelved', { alarm, by, note })
    case 'alarm.unshelved':
      return t('timeline.alarm.unshelved', { alarm, by })
    case 'alarm.silenced':
      return t('timeline.alarm.silenced', { alarm, by })
    case 'alarm.assigned':
      return t('timeline.alarm.assigned', {
        alarm,
        assignee: data.assignee ?? t('timeline.nobody'),
        by,
      })
    case 'alarm.escalated':
      return t('timeline.alarm.escalated', { alarm, level: data.level ?? '?' })
    case 'alarm.closed':
      return t('timeline.alarm.closed', { alarm })
    case 'siren.fault': {
      const reason = data.reason ?? t('timeline.noAnswer')
      return data.command
        ? t('timeline.sirenFault', { who, command: data.command, reason })
        : t('timeline.sirenSilent', { who, reason })
    }
    default:
      return `${who} ${event.type}`.trim()
  }
}

/** `HH:MM:SS` in the browser's time zone. */
export function clockTime(at: number): string {
  return formatTime(at, { hour12: false })
}

/** An instant from a URL's `?at=` (ISO 8601), when there is a valid one. */
export function parseAt(value: unknown): number | null {
  if (typeof value !== 'string' || !value) return null
  const at = Date.parse(value)
  return Number.isNaN(at) ? null : at
}

export interface Marker {
  /** The first event's instant (ms), where a click takes the replay. */
  at: number
  left: string
  severity: Severity
  events: ReplayEvent[]
  label: string
}

const RANK: Record<Severity, number> = { critical: 2, warning: 1, info: 0 }

/**
 * The markers of a span: its notable events (critical and warnings: a danger
 * zone entered, a door forced or stuck, a source lost), those close together
 * (within `1 / slots` of the span) as one, the most severe showing.
 */
export function markersOf(events: readonly ReplayEvent[], span: Span, slots = 120): Marker[] {
  const groups = new Map<number, ReplayEvent[]>()
  for (const event of events) {
    // Notable events only, people's comings and goings at time clocks (ADR-0025), and
    // what happened to alarms (ADR-0027).
    const always = /^(attendance|alarm|siren)\./.test(event.type)
    if (severityOf(event) === 'info' && !always) continue
    const slot = Math.round((percentOf(Date.parse(event.ts), span) / 100) * slots)
    const group = groups.get(slot)
    if (group) group.push(event)
    else groups.set(slot, [event])
  }
  return [...groups.entries()]
    .sort(([a], [b]) => a - b)
    .map(([slot, group]) => {
      const worst = group.reduce((a, b) => (RANK[severityOf(b)] > RANK[severityOf(a)] ? b : a))
      const at = Date.parse(group[0]!.ts)
      const lines = group.slice(0, 5).map((e) => `${clockTime(Date.parse(e.ts))} · ${describe(e)}`)
      const more = group.length - 5
      if (more > 0) lines.push(i18n.global.t('timeline.more', { n: more }, more))
      return {
        at,
        left: `${(slot / slots) * 100}%`,
        severity: severityOf(worst),
        events: group,
        label: lines.join('\n'),
      }
    })
}
