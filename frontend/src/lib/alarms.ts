/**
 * A view's alarms (ADR-0027), as the WebSocket tells them: all of them in the
 * snapshot, then what changed (`alarms` messages). Most pressing first: by
 * priority, then waiting (active, not acknowledged) before the others,
 * then oldest first.
 */
import type { AlarmOccurrence, ReplayEvent, WsMessage } from '@floormesh/contracts'
import { i18n } from '@/i18n'
import { formatTime } from '@/lib/format'

export type Priority = AlarmOccurrence['priority']

export const PRIORITIES: readonly Priority[] = ['urgent', 'high', 'medium', 'low']

export const PRIORITY_COLORS: Record<Priority, string> = {
  urgent: '#e24b4a',
  high: '#ef9f27',
  medium: '#378add',
  low: '#5d6773',
}

/** How long an alarm may be shelved for: the duration the server takes, in minutes. */
export const SHELVE_FOR: readonly { duration: string; minutes: number }[] = [
  { duration: '15m', minutes: 15 },
  { duration: '30m', minutes: 30 },
  { duration: '1h', minutes: 60 },
  { duration: '4h', minutes: 240 },
  { duration: '8h', minutes: 480 },
]

/** A shelving's length as a person reads it: "15 minutes", "1 hour". */
export function shelveLabel(minutes: number): string {
  const { t } = i18n.global
  return minutes % 60
    ? t('alarms.minutes', { n: minutes }, minutes)
    : t('alarms.hours', { n: minutes / 60 }, minutes / 60)
}

export function isShelved(alarm: AlarmOccurrence, now = Date.now()): boolean {
  return alarm.shelved_until !== null && Date.parse(alarm.shelved_until) > now
}

/** Active and nobody acknowledged it: it asks someone to act. */
export function isWaiting(alarm: AlarmOccurrence, now = Date.now()): boolean {
  return alarm.active && !alarm.acknowledged && !isShelved(alarm, now)
}

/** Some alarm waits for someone: the alarm bar shows, and a link leads to the alarms. */
export function someWaiting(alarms: readonly AlarmOccurrence[], now = Date.now()): boolean {
  return alarms.some((a) => isWaiting(a, now))
}

/** What the keyboard reaches. */
const FOCUSABLE = [
  'button:not(:disabled)',
  'input:not(:disabled)',
  'select:not(:disabled)',
  'textarea:not(:disabled)',
  'a[href]',
  '[tabindex]:not([tabindex="-1"])',
]

/**
 * Where the keyboard goes in the Alarms panel's window, from the link to the alarms:
 * the first waiting alarm's «Acknowledge», else the panel's first control, else the window's.
 */
export function alarmsFocus(panel: ParentNode | null | undefined): HTMLElement | null {
  if (!panel) return null
  return (
    panel.querySelector<HTMLElement>('li[data-waiting] button[name=acknowledge]:not(:disabled)') ??
    panel.querySelector<HTMLElement>(FOCUSABLE.map((s) => `.alarms-panel ${s}`).join(', ')) ??
    panel.querySelector<HTMLElement>(FOCUSABLE.join(', '))
  )
}

export function compareAlarms(a: AlarmOccurrence, b: AlarmOccurrence, now = Date.now()): number {
  return (
    PRIORITIES.indexOf(a.priority) - PRIORITIES.indexOf(b.priority) ||
    Number(isWaiting(b, now)) - Number(isWaiting(a, now)) ||
    Date.parse(a.raised_at) - Date.parse(b.raised_at)
  )
}

/** What an alarm is now, in a few words: "active, not acknowledged", "returned, shelved". */
export function describeAlarm(alarm: AlarmOccurrence, now = Date.now()): string {
  const { t } = i18n.global
  const parts = [alarm.active ? t('alarms.active') : t('alarms.returned')]
  if (alarm.acknowledged) {
    parts.push(
      alarm.acknowledged_by
        ? t('alarms.acknowledgedBy', { who: alarm.acknowledged_by })
        : t('alarms.acknowledged'),
    )
  } else {
    parts.push(t('alarms.notAcknowledged'))
  }
  if (isShelved(alarm, now) && alarm.shelved_until) {
    parts.push(t('alarms.shelvedUntil', { time: formatTime(alarm.shelved_until) }))
  }
  if (alarm.silenced_at && !alarm.acknowledged) parts.push(t('alarms.silenced'))
  if (alarm.assigned_to) parts.push(t('alarms.assignedTo', { who: alarm.assigned_to }))
  return parts.join(', ')
}

/**
 * The alarms of a replay at `at`, from its events (ADR-0027): each one as its last event
 * before then says, those closed or shelved left out. One open since before the events
 * read, with nothing happening to it, is not known.
 */
export function alarmsAt(events: readonly ReplayEvent[], at: number): AlarmOccurrence[] {
  const found = new Map<string, AlarmOccurrence>()
  for (const event of events) {
    if (!event.type.startsWith('alarm.') || Date.parse(event.ts) > at) continue
    const data = event.data as Record<string, unknown>
    const id = String(data.occurrence)
    const before = found.get(id)
    if (event.type === 'alarm.closed') {
      found.delete(id)
      continue
    }
    found.set(id, {
      id,
      rule: String(data.rule),
      title: String(data.title ?? data.rule),
      priority: (data.priority as Priority) ?? 'medium',
      subject: event.entity_id ?? String(data.subject),
      subject_type: data.subject_type === 'place' ? 'place' : 'entity',
      active: data.active === true,
      acknowledged: data.acknowledged === true,
      raised_at: before?.raised_at ?? event.ts,
      acknowledged_at: before?.acknowledged_at ?? null,
      acknowledged_by:
        event.type === 'alarm.acknowledged'
          ? ((data.actor as string | null) ?? null)
          : (before?.acknowledged_by ?? null),
      note:
        event.type === 'alarm.acknowledged'
          ? ((data.note as string | null) ?? null)
          : (before?.note ?? null),
      returned_at: data.active === true ? null : (before?.returned_at ?? event.ts),
      closed_at: null,
      shelved_until: null,
      silenced_at: data.silenced === true ? event.ts : null,
      assigned_to: before?.assigned_to ?? null,
      escalation: typeof data.level === 'number' ? data.level : (before?.escalation ?? 0),
      escalated_at: null,
      message: (data.message as string | null) ?? before?.message ?? null,
      data: { floor: (data.floor as string | null) ?? null },
    })
    if (data.shelved === true) found.delete(id)
  }
  return [...found.values()].sort((a, b) => compareAlarms(a, b, at))
}

export class AlarmBook {
  private readonly alarms = new Map<string, AlarmOccurrence>()

  /** Take a message in; the alarms that just started waiting (for sound and notices). */
  apply(message: WsMessage): AlarmOccurrence[] {
    const now = Date.now()
    if (message.type === 'snapshot') {
      const before = new Map(this.alarms)
      this.alarms.clear()
      for (const alarm of message.alarms ?? []) this.alarms.set(alarm.id, alarm)
      return (message.alarms ?? []).filter(
        (a) => isWaiting(a, now) && !(before.has(a.id) && isWaiting(before.get(a.id)!, now)),
      )
    }
    if (message.type !== 'alarms') return []
    const fresh: AlarmOccurrence[] = []
    for (const id of message.gone) this.alarms.delete(id)
    for (const alarm of message.alarms) {
      const before = this.alarms.get(alarm.id)
      if (isWaiting(alarm, now) && !(before && isWaiting(before, now))) fresh.push(alarm)
      this.alarms.set(alarm.id, alarm)
    }
    return fresh
  }

  /** Replace one alarm with what a REST call answered (it may come before the message). */
  update(alarm: AlarmOccurrence): void {
    if (alarm.closed_at) this.alarms.delete(alarm.id)
    else this.alarms.set(alarm.id, alarm)
  }

  clear(): void {
    this.alarms.clear()
  }

  get size(): number {
    return this.alarms.size
  }

  list(now = Date.now()): AlarmOccurrence[] {
    return [...this.alarms.values()].sort((a, b) => compareAlarms(a, b, now))
  }

  get(id: string): AlarmOccurrence | undefined {
    return this.alarms.get(id)
  }

  /** The alarms about one entity. */
  of(entityId: string, now = Date.now()): AlarmOccurrence[] {
    return this.list(now).filter((a) => a.subject_type === 'entity' && a.subject === entityId)
  }

  /** How many alarms wait, by priority. */
  waiting(now = Date.now()): Record<Priority, number> {
    const counts: Record<Priority, number> = { urgent: 0, high: 0, medium: 0, low: 0 }
    for (const alarm of this.alarms.values()) if (isWaiting(alarm, now)) counts[alarm.priority]++
    return counts
  }
}
