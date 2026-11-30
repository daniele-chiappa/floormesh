/**
 * Flat strips along polylines on a floor, written as triangles straight into a
 * preallocated buffer: trails and routes, rebuilt several times a second for
 * every entity that has one. Joints are mitred, so a translucent strip has no
 * darker overlaps where its pieces meet; on sharp turns the mitre is cut short.
 */

/** Floats of one piece of strip: two triangles of three points, three coordinates each. */
export const PIECE_FLOATS = 18

/** The longest mitre, in half widths: sharper turns get a shorter one. */
export const MITRE_LIMIT = 2

/** Points side by side, `xs[i]` and `ys[i]` from `start` to `end` (a `Trail` is one). */
export interface StripPath {
  readonly xs: ArrayLike<number>
  readonly ys: ArrayLike<number>
  readonly start: number
  readonly end: number
}

/**
 * Write the strip along `path` (site metres), `half` metres to each side, at
 * world height `height` (or each point at its own, `height[i]` for `xs[i]`: a trail
 * up the stairs), into `out` from `offset`, in world coordinates (y up:
 * site `(x, y)` is `(x, −y)` on the ground). Points closer than `minStep` metres
 * to the last one kept are skipped, the last point never: a trail keeps a point
 * every few centimetres, more than a few pixels can show. At most one piece per
 * segment, so `out` needs `(end − start − 1) × PIECE_FLOATS` floats from
 * `offset`. Returns the offset after the strip.
 */
export function writeStrip(
  out: Float32Array,
  offset: number,
  path: StripPath,
  height: number | ArrayLike<number>,
  half: number,
  minStep = 0,
): number {
  const { xs, ys, start } = path
  const heights = typeof height === 'number' ? null : height
  let o = offset
  // Normals of the segments before and after the point (unit, site metres).
  let bx = 0
  let by = 0
  let before = false
  // Left and right edges at the previous point.
  let lx = 0
  let ly = 0
  let rx = 0
  let ry = 0
  let lh = 0
  // Squares and Math.sqrt: Math.hypot is several times slower, on every point of every trail.
  const minSquared = minStep * minStep
  const last = path.end - 1
  for (let i = start, next = start; i <= last; i = next) {
    const px = xs[i]!
    const py = ys[i]!
    next = i + 1
    while (next < last && squared(xs[next]! - px, ys[next]! - py) < minSquared) next++
    let ax = bx
    let ay = by
    let after = false
    if (next <= last) {
      const dx = xs[next]! - px
      const dy = ys[next]! - py
      const length = Math.sqrt(squared(dx, dy))
      if (length > 1e-9) {
        ax = -dy / length
        ay = dx / length
        after = true
      }
    }
    if (!before) {
      bx = ax
      by = ay
    }
    // Across the point: along the mitre, long enough for the strip to keep its width.
    let sx = bx * half
    let sy = by * half
    const mx = bx + ax
    const my = by + ay
    const m = Math.sqrt(squared(mx, my))
    if (m > 1e-9) {
      const scale = half / Math.max((mx * ax + my * ay) / m, 1 / MITRE_LIMIT)
      sx = (mx / m) * scale
      sy = (my / m) * scale
    }
    const nlx = px + sx
    const nly = py + sy
    const nrx = px - sx
    const nry = py - sy
    const h = heights ? heights[i]! : (height as number)
    if (i > start) o = writeQuad(out, o, lx, ly, rx, ry, nlx, nly, nrx, nry, lh, h)
    lh = h
    lx = nlx
    ly = nly
    rx = nrx
    ry = nry
    bx = ax
    by = ay
    before = before || after
  }
  return o
}

/** Write one straight piece from `(x1, y1)` to `(x2, y2)`, as `writeStrip` does. */
export function writeSegment(
  out: Float32Array,
  offset: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
  height: number,
  half: number,
): number {
  const length = Math.sqrt(squared(x2 - x1, y2 - y1))
  if (length < 1e-9) return offset
  const sx = (-(y2 - y1) / length) * half
  const sy = ((x2 - x1) / length) * half
  return writeQuad(
    out,
    offset,
    x1 + sx,
    y1 + sy,
    x1 - sx,
    y1 - sy,
    x2 + sx,
    y2 + sy,
    x2 - sx,
    y2 - sy,
    height,
    height,
  )
}

/**
 * Write a piece straight up at `(x, y)`, from height `h1` to `h2`, `2 × half` wide: two
 * quads crossed, along x and along y, so that it shows from any side (2 pieces).
 */
export function writeVertical(
  out: Float32Array,
  offset: number,
  x: number,
  y: number,
  h1: number,
  h2: number,
  half: number,
): number {
  if (Math.abs(h2 - h1) < 1e-9) return offset
  const o = writeQuad(out, offset, x - half, y, x + half, y, x - half, y, x + half, y, h1, h2)
  return writeQuad(out, o, x, y - half, x, y + half, x, y - half, x, y + half, h1, h2)
}

/** Two triangles between the edges at one end (l1, r1, at height `h1`) and at the other
 * (l2, r2, at `h2`). */
function writeQuad(
  out: Float32Array,
  offset: number,
  l1x: number,
  l1y: number,
  r1x: number,
  r1y: number,
  l2x: number,
  l2y: number,
  r2x: number,
  r2y: number,
  h1: number,
  h2: number,
): number {
  let o = offset
  o = writeVertex(out, o, l1x, l1y, h1)
  o = writeVertex(out, o, r1x, r1y, h1)
  o = writeVertex(out, o, l2x, l2y, h2)
  o = writeVertex(out, o, l2x, l2y, h2)
  o = writeVertex(out, o, r1x, r1y, h1)
  return writeVertex(out, o, r2x, r2y, h2)
}

function squared(dx: number, dy: number): number {
  return dx * dx + dy * dy
}

function writeVertex(out: Float32Array, o: number, x: number, y: number, height: number): number {
  out[o] = x
  out[o + 1] = height
  out[o + 2] = -y
  return o + 3
}
