/**
 * Containers (ADR-0021): a cabinet holds switches, which the map does not draw.
 * Its badge says how many it holds, coloured by the worst severity among them.
 * In 3D, a container whose model has slots (a cabinet's units, ADR-0022) shows
 * the devices that have one (`attributes.slot`) inside it, at their height.
 */

import type { LiveEntity, Slots } from '@floormesh/contracts'
import { texts } from './texts'

export type Severity = 'info' | 'warning' | 'critical'

export interface Badge {
  count: number
  /** The worst severity of what is inside, `null` when nothing reports one. */
  severity: Severity | null
}

const ORDER: readonly Severity[] = ['info', 'warning', 'critical']

/** The badge of every entity holding others (directly), by its id. */
export function containerBadges(entities: Iterable<LiveEntity>): Map<string, Badge> {
  const badges = new Map<string, Badge>()
  for (const entity of entities) {
    if (!entity.parent) continue
    const badge = badges.get(entity.parent) ?? { count: 0, severity: null }
    badge.count += 1
    const severity = entity.widget.severity ?? null
    const worse =
      !badge.severity || (severity && ORDER.indexOf(severity) > ORDER.indexOf(badge.severity))
    if (severity && worse) badge.severity = severity
    badges.set(entity.parent, badge)
  }
  return badges
}

/** The badge's colour for a severity. */
export function severityColor(severity: Severity | null): string {
  switch (severity) {
    case 'critical':
      return '#e24b4a'
    case 'warning':
      return '#ef9f27'
    case 'info':
      return '#378add'
    default:
      return '#5d6773'
  }
}

/** Where a device sits in its container: its lowest slot, and how many it takes. */
export interface SlotUse {
  id: string
  slot: number
  units: number
}

/** A device's slot, from `attributes.slot` (from 1) and `attributes.units` (1 by default). */
export function slotOf(entity: LiveEntity): SlotUse | null {
  const { slot, units } = entity.attributes as { slot?: unknown; units?: unknown }
  if (typeof slot !== 'number' || !Number.isInteger(slot) || slot < 1) return null
  const size = typeof units === 'number' && units >= 1 ? Math.round(units) : 1
  return { id: entity.id, slot, units: size }
}

/** What is wrong with the devices in `count` slots: sharing a slot, or not fitting. */
export function slotProblems(uses: readonly SlotUse[], count: number): string[] {
  const problems: string[] = []
  const sorted = [...uses].sort((a, b) => a.slot - b.slot || a.id.localeCompare(b.id))
  for (const use of sorted) {
    const last = use.slot + use.units - 1
    if (last > count) problems.push(texts().doesNotFit(use.id, `U${use.slot}–U${last}`, count))
  }
  for (let i = 0; i < sorted.length; i++) {
    for (let j = i + 1; j < sorted.length; j++) {
      const [a, b] = [sorted[i]!, sorted[j]!]
      const from = Math.max(a.slot, b.slot)
      const to = Math.min(a.slot + a.units, b.slot + b.units) - 1
      if (from <= to)
        problems.push(texts().shareUnits(a.id, b.id, `U${from}${to > from ? `–U${to}` : ''}`))
    }
  }
  return problems
}

/**
 * Where a device in a slot is drawn: its front (`front`, metres ahead of its origin)
 * on the container's rails, at its slot's height, turned with the container.
 */
export function slotPlacement(
  container: { x: number; y: number; z: number; theta: number },
  slots: Slots,
  use: SlotUse,
  front: number,
): { x: number; y: number; z: number; theta: number } {
  const [ox, oy, oz] = slots.origin
  const along = ox - front
  const cos = Math.cos(container.theta)
  const sin = Math.sin(container.theta)
  return {
    x: container.x + along * cos - oy * sin,
    y: container.y + along * sin + oy * cos,
    z: container.z + oz + (use.slot - 1) * slots.pitch,
    theta: container.theta,
  }
}
