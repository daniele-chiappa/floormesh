/**
 * Per-instance part colours (spec §9.3): one texel per (instance, part).
 *
 * The palette is a `16 × capacity` RGBA byte image. A texel holds a part's
 * override colour (sRGB, as the server sends it) and, in alpha, a code:
 * `effect + (has colour ? 4 : 0)`, with effects `none` 0, `blink` 1, `pulse` 2.
 * A texel of zeros means "no override": the part keeps its vertex colour.
 * Recolouring a part is writing four bytes, and every instance of a widget
 * stays in one draw call.
 */

import type { PartStyle } from '@floormesh/contracts'

export const MAX_PARTS = 16
export const EFFECT_CODES = { none: 0, blink: 1, pulse: 2 } as const
export const HAS_COLOR = 4

export function parseColor(color: string): [number, number, number] | null {
  const match = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(color.trim())
  if (!match) return null
  let hex = match[1]!
  if (hex.length === 3) hex = [...hex].map((c) => c + c).join('')
  return [
    parseInt(hex.slice(0, 2), 16),
    parseInt(hex.slice(2, 4), 16),
    parseInt(hex.slice(4, 6), 16),
  ]
}

export function encodeStyle(style: PartStyle | undefined): [number, number, number, number] {
  if (!style) return [0, 0, 0, 0]
  const rgb = style.color ? parseColor(style.color) : null
  const effect = EFFECT_CODES[style.effect ?? 'none']
  if (!rgb && effect === 0) return [0, 0, 0, 0]
  const [r, g, b] = rgb ?? [0, 0, 0]
  return [r, g, b, effect + (rgb ? HAS_COLOR : 0)]
}

export class Palette {
  data: Uint8Array
  capacity: number
  /** Bumped whenever the bytes change, so the GPU copy knows to refresh. */
  version = 0

  constructor(capacity: number) {
    this.capacity = capacity
    this.data = new Uint8Array(MAX_PARTS * capacity * 4)
  }

  /** Write an instance's part styles (`parts` by name, `names` in widget order). Returns whether anything changed. */
  set(
    instance: number,
    parts: Readonly<Record<string, PartStyle | undefined>>,
    names: readonly string[],
  ): boolean {
    let changed = false
    for (let part = 0; part < MAX_PARTS; part++) {
      const name = names[part]
      const texel = encodeStyle(name === undefined ? undefined : parts[name])
      const offset = (instance * MAX_PARTS + part) * 4
      for (let c = 0; c < 4; c++) {
        if (this.data[offset + c] !== texel[c]) {
          this.data[offset + c] = texel[c]!
          changed = true
        }
      }
    }
    if (changed) this.version++
    return changed
  }

  /** Copy instance `from` over instance `to` (removal by swapping with the last). */
  move(from: number, to: number): void {
    const size = MAX_PARTS * 4
    this.data.copyWithin(to * size, from * size, from * size + size)
    this.data.fill(0, from * size, from * size + size)
    this.version++
  }

  /** Room for at least `capacity` instances; returns whether the image was reallocated. */
  reserve(capacity: number): boolean {
    if (capacity <= this.capacity) return false
    let next = this.capacity
    while (next < capacity) next *= 2
    const data = new Uint8Array(MAX_PARTS * next * 4)
    data.set(this.data)
    this.data = data
    this.capacity = next
    this.version++
    return true
  }
}
