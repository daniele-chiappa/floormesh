/**
 * Places (ADR-0025): zones with a level or a parent, in a tree. The server
 * resolves each zone's parent when it builds the map (`properties.parent`);
 * this orders them root first for the editor and the live view.
 */

import type { FloorScene, IndicatorValue, PlaceEnergy } from '@floormesh/contracts'
import { carrierName, rateUnit } from '@/lib/energy'

/** Levels after ISA-95, suggested by the editor; sites may name theirs as they like. */
export const PLACE_LEVELS = ['site', 'area', 'department', 'work_centre', 'work_unit'] as const

export interface PlaceNode {
  id: string
  name: string | null
  level: string | null
  parent: string | null
}

export interface PlaceRow extends PlaceNode {
  depth: number
}

const text = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)

/** The places of a floor scene, as the server built them. */
export function placesOfScene(scene: Pick<FloorScene, 'primitives'>): PlaceNode[] {
  const zones = scene.primitives.filter((p) => p.kind === 'zone')
  const ids = new Set(zones.map((z) => z.id))
  const parents = new Set(
    zones.map((z) => text(z.properties.parent)).filter((p): p is string => !!p && ids.has(p)),
  )
  return zones
    .filter((z) => text(z.properties.level) || text(z.properties.parent) || parents.has(z.id))
    .map((z) => {
      const parent = text(z.properties.parent)
      return {
        id: z.id,
        name: text(z.properties.name),
        level: text(z.properties.level),
        parent: parent && ids.has(parent) ? parent : null,
      }
    })
}

/** Root first, each followed by the places under it, by name. */
export function depthFirst<T extends PlaceNode>(places: readonly T[]): (T & { depth: number })[] {
  const byId = new Map(places.map((p) => [p.id, p]))
  const label = (p: PlaceNode) => (p.name ?? p.id).toLowerCase()
  const byName = (a: T, b: T) => label(a).localeCompare(label(b)) || a.id.localeCompare(b.id)
  const children = new Map<string, T[]>()
  for (const place of places) {
    if (place.parent && byId.has(place.parent)) {
      children.set(place.parent, [...(children.get(place.parent) ?? []), place])
    }
  }
  const rows: (T & { depth: number })[] = []
  const seen = new Set<string>()
  const visit = (place: T, depth: number) => {
    if (seen.has(place.id)) return // a cycle the server would have cut
    seen.add(place.id)
    rows.push({ ...place, depth })
    for (const child of [...(children.get(place.id) ?? [])].sort(byName)) visit(child, depth + 1)
  }
  for (const root of places.filter((p) => !p.parent || !byId.has(p.parent)).sort(byName)) {
    visit(root, 0)
  }
  return rows
}

/** "rate 150 · running 0.7", for a place's metrics (ADR-0026); unknown ones left out. */
export function describeMetrics(metrics: Record<string, number | null | undefined>): string {
  return Object.entries(metrics)
    .filter((entry): entry is [string, number] => typeof entry[1] === 'number')
    .map(([name, value]) => `${name.replace(/_/g, ' ')} ${Number(value.toPrecision(3))}`)
    .join(' · ')
}

const round = (value: number) => Number(value.toPrecision(3))

/** "electricity 42.1 kW · gas 3.2 Sm3/h", for what a place uses now (ADR-0048). */
export function describeEnergy(energy: readonly PlaceEnergy[]): string {
  return energy
    .filter((e) => typeof e.rate === 'number')
    .map((e) => `${carrierName(e.carrier)} ${round(e.rate!)} ${rateUnit(e.unit)}`)
    .join(' · ')
}

/** "Energy per piece 0.42 kWh/piece", an indicator now; `–` when it cannot be told. */
export function describeIndicator(indicator: IndicatorValue): string {
  const value = typeof indicator.value === 'number' ? `${round(indicator.value)}` : '–'
  const unit = indicator.unit && typeof indicator.value === 'number' ? ` ${indicator.unit}` : ''
  return `${indicator.name ?? indicator.id.replace(/_/g, ' ')} ${value}${unit}`
}

/** "2 agv · 1 cart", for what a place holds. */
export function describeContents(entities: Record<string, number | undefined>): string {
  return Object.entries(entities)
    .filter(([, n]) => n)
    .map(([kind, n]) => `${n} ${kind}`)
    .join(' · ')
}
