/** Walls' faces: a line moved sideways segment by segment (iteration 18, ADR-0062). */

import type { Pt } from '../../core/editor/geometry'

/**
 * `points` with each segment moved sideways by its own distance (left when positive), the
 * corners where the moved segments meet; a closed path comes back without its last point.
 */
export function offsetEach(
  points: readonly Pt[],
  distances: readonly number[],
  closed: boolean,
): Pt[] {
  const n = points.length
  const segments = closed ? n : n - 1
  const moved: [Pt, Pt][] = []
  for (let i = 0; i < segments; i++) {
    const a = points[i]!
    const b = points[(i + 1) % n]!
    const length = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1
    const nx = -(b[1] - a[1]) / length
    const ny = (b[0] - a[0]) / length
    const d = distances[i] ?? 0
    moved.push([
      [a[0] + nx * d, a[1] + ny * d],
      [b[0] + nx * d, b[1] + ny * d],
    ])
  }
  const result: Pt[] = []
  for (let i = 0; i < n; i++) {
    const before = closed ? moved[(i - 1 + segments) % segments] : moved[i - 1]
    const after = closed ? moved[i % segments] : moved[i]
    if (!before) result.push(after![0])
    else if (!after) result.push(before[1])
    else result.push(meet(before, after) ?? after[0])
  }
  return result
}

function meet([a, b]: [Pt, Pt], [c, d]: [Pt, Pt]): Pt | null {
  const r: Pt = [b[0] - a[0], b[1] - a[1]]
  const s: Pt = [d[0] - c[0], d[1] - c[1]]
  const denominator = r[0] * s[1] - r[1] * s[0]
  if (Math.abs(denominator) < 1e-12) return null
  const t = ((c[0] - a[0]) * s[1] - (c[1] - a[1]) * s[0]) / denominator
  return [a[0] + r[0] * t, a[1] + r[1] * t]
}
