/**
 * Widget bindings in 3D (ADR-0019): `nodes.<part>.position.<axis>` moves that
 * part of an entity's model by the value the server computed, along the
 * model's axis (glTF: y up), turned with the entity (`InstanceGroup.setOffsets`).
 * Node names are part names; rotation and scale bindings are not drawn.
 */

const POSITION = /^nodes\.([A-Za-z0-9_-]+)\.position\.([xyz])$/

export type Offset = [x: number, y: number, z: number]

/** Offsets by part index, from a resolved widget's `view3d.bindings`. */
export function bindingOffsets(
  bindings: Record<string, unknown>,
  parts: readonly string[],
): Map<number, Offset> {
  const offsets = new Map<number, Offset>()
  for (const [target, value] of Object.entries(bindings)) {
    const match = POSITION.exec(target)
    const amount = typeof value === 'number' && Number.isFinite(value) ? value : null
    if (!match || amount === null) continue
    const index = parts.indexOf(match[1]!)
    if (index < 0) continue
    const offset = offsets.get(index) ?? [0, 0, 0]
    offset['xyz'.indexOf(match[2]!)] = amount
    offsets.set(index, offset)
  }
  return offsets
}
