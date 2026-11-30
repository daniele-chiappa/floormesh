import { describe, expect, it } from 'vitest'

import { containerBadges, severityColor, slotOf, slotPlacement, slotProblems } from '../containers'
import { entity, widget } from './fixtures'

describe('container badges', () => {
  it('count what is inside, coloured by the worst severity', () => {
    const t = '2026-09-27T12:00:00Z'
    const inside = (id: string, parent: string, severity: 'info' | 'warning' | 'critical' | null) =>
      entity(id, 0, 0, t, { parent, widget: widget({ severity }) })
    const badges = containerBadges([
      entity('CAB-A', 0, 0, t),
      inside('SW-1', 'CAB-A', null),
      inside('SW-2', 'CAB-A', 'warning'),
      inside('SW-3', 'CAB-A', 'info'),
      inside('SW-9', 'CAB-B', 'critical'),
    ])
    expect(badges.get('CAB-A')).toEqual({ count: 3, severity: 'warning' })
    expect(badges.get('CAB-B')).toEqual({ count: 1, severity: 'critical' })
    expect(badges.has('SW-1')).toBe(false)
    expect(severityColor('critical')).toBe('#e24b4a')
    expect(severityColor(null)).toBe('#5d6773')
  })
})

describe('slots', () => {
  const t = '2026-09-27T12:00:00Z'
  const device = (id: string, attributes: Record<string, unknown>) =>
    entity(id, 0, 0, t, { parent: 'CAB-A', attributes })

  it('are read from the devices, one unit by default', () => {
    expect(slotOf(device('SW-1', { slot: 38 }))).toEqual({ id: 'SW-1', slot: 38, units: 1 })
    expect(slotOf(device('SW-2', { slot: 3, units: 2 }))).toEqual({ id: 'SW-2', slot: 3, units: 2 })
    expect(slotOf(device('SW-3', {}))).toBeNull()
    expect(slotOf(device('SW-4', { slot: 0 }))).toBeNull()
    expect(slotOf(device('SW-5', { slot: '3' }))).toBeNull()
  })

  it('warn of devices sharing one, or not fitting', () => {
    const uses = [
      { id: 'SW-1', slot: 10, units: 2 },
      { id: 'SW-2', slot: 11, units: 1 },
      { id: 'PP-1', slot: 41, units: 2 },
      { id: 'SW-3', slot: 20, units: 1 },
    ]
    expect(slotProblems(uses, 42)).toEqual(['SW-1 and SW-2 share U11'])
    expect(slotProblems(uses, 41)).toEqual([
      'PP-1 does not fit: U41–U42 of 41',
      'SW-1 and SW-2 share U11',
    ])
    expect(
      slotProblems(
        [
          { id: 'A', slot: 1, units: 3 },
          { id: 'B', slot: 2, units: 3 },
        ],
        10,
      ),
    ).toEqual(['A and B share U2–U3'])
  })

  it('place a device with its front on the rails, at its height, turned with its cabinet', () => {
    const slots = { origin: [0.33, 0, 0.1] as [number, number, number], pitch: 0.04445, count: 42 }
    const at = slotPlacement(
      { x: 2, y: 15, z: 0, theta: Math.PI / 2 },
      slots,
      { id: 'SW', slot: 38, units: 1 },
      0.15,
    )
    expect(at.x).toBeCloseTo(2)
    expect(at.y).toBeCloseTo(15 + 0.18) // 0.33 - 0.15 ahead, towards +y
    expect(at.z).toBeCloseTo(0.1 + 37 * 0.04445)
    expect(at.theta).toBeCloseTo(Math.PI / 2)
  })
})
