/**
 * Copying sketch items to another floor of the map (ADR-0020): columns,
 * shafts and stairs that go through several floors, drawn once. The copies
 * keep their geometry and properties, with ids of their own on that floor.
 */

import type { SketchDocument, SketchFeature } from '@floormesh/contracts'
import type { EditorItem } from '@floormesh/engine/editor'

/** The target floor's sketch with copies of `items` at the end, and the copies' ids. */
export function copyToFloor(
  items: readonly EditorItem[],
  target: SketchDocument,
  floor: string,
): { sketch: SketchDocument; ids: string[] } {
  const existing = target.features ?? []
  const taken = new Set(
    existing.flatMap((f) => (typeof f.properties.id === 'string' ? [f.properties.id] : [])),
  )
  const suffix = floor.toLowerCase().replace(/[^a-z0-9_-]+/g, '-')
  const ids: string[] = []
  const copies: SketchFeature[] = items.map((item) => {
    let id = item.id.endsWith(`-${suffix}`) ? item.id : `${item.id}-${suffix}`
    for (let n = 2; taken.has(id); n++) id = `${item.id}-${suffix}-${n}`
    taken.add(id)
    ids.push(id)
    return {
      type: 'Feature',
      geometry: structuredClone(item.geometry),
      properties: { ...structuredClone(item.properties), id },
    } as SketchFeature
  })
  return { sketch: { ...target, features: [...existing, ...copies] }, ids }
}
