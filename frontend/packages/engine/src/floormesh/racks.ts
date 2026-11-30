/**
 * Structured racks (ADR-0040): straight runs cut into bays, levels and slots.
 *
 * A run is a rectangle from its `origin`, `length` metres along `theta` and `depth`
 * metres to its left; its first side faces the right of its direction. The server
 * (`floormesh.mapping.racks`) works runs and location codes out the same way, and the
 * editor's preview needs them before a build: both pass `contracts/editing/racks.json`.
 */

import type { RackStructure } from '@floormesh/contracts'
import { texts } from './texts'

export type Pt = readonly [number, number]

export interface Run {
  origin: [number, number]
  theta: number
  length: number
  depth: number
}

/** Default bay widths by rack type (metres). */
export const BAY_WIDTHS: Record<RackStructure['type'], number> = { pallet: 2.7, shelving: 1 }
export const MAX_BAYS = 1000
export const MAX_LEVELS = 30
export const MAX_SLOTS = 20

const SAME = 1e-6

const round = (value: number, digits: number) => {
  const scale = 10 ** digits
  return Math.round(value * scale) / scale + 0
}

function rounded(origin: Pt, theta: number, length: number, depth: number): Run {
  return {
    origin: [round(origin[0], 3), round(origin[1], 3)],
    theta: round(theta, 6),
    length: round(length, 3),
    depth: round(depth, 3),
  }
}

/** The run of a centre line from `a` to `b`, `depth` wide; `null` if it has no length. */
export function runOfSegment(a: Pt, b: Pt, depth: number): Run | null {
  const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
  const length = Math.hypot(dx, dy)
  if (length < SAME) return null
  const [nx, ny] = [-dy / length, dx / length]
  return rounded(
    [a[0] - (nx * depth) / 2, a[1] - (ny * depth) / 2],
    Math.atan2(dy, dx),
    length,
    depth,
  )
}

/**
 * The rectangle around a footprint along its longest edge. Of edges as long, the one
 * pointing most along +x, then +y, wins: a rectangle drawn along x runs left to right.
 */
export function runOfRing(ring: readonly Pt[]): Run | null {
  let points = [...ring]
  const last = points[points.length - 1]
  if (points.length > 1 && last && same(points[0]!, last)) points = points.slice(0, -1)
  if (points.length < 3) return null
  if (signedArea(points) < 0) points.reverse()
  const edges = points.map((a, i) => [a, points[(i + 1) % points.length]!] as const)
  const longest = Math.max(...edges.map(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1])))
  if (longest < SAME) return null
  let best: readonly [Pt, Pt] | null = null
  for (const edge of edges) {
    const [a, b] = edge
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) < longest - SAME) continue
    if (!best || prefer(edge, best, longest)) best = edge
  }
  const [a, b] = best!
  const [ux, uy] = [(b[0] - a[0]) / longest, (b[1] - a[1]) / longest]
  const [nx, ny] = [-uy, ux]
  const along = points.map(([x, y]) => (x - a[0]) * ux + (y - a[1]) * uy)
  const across = points.map(([x, y]) => (x - a[0]) * nx + (y - a[1]) * ny)
  const [u, v] = [Math.min(...along), Math.min(...across)]
  const depth = Math.max(...across) - v
  if (depth < SAME) return null
  return rounded(
    [a[0] + ux * u + nx * v, a[1] + uy * u + ny * v],
    Math.atan2(uy, ux),
    Math.max(...along) - u,
    depth,
  )
}

/** Whether `edge` points more along +x (then +y) than `than`. */
function prefer(edge: readonly [Pt, Pt], than: readonly [Pt, Pt], length: number): boolean {
  const dx = (edge[1][0] - edge[0][0]) / length
  const dy = (edge[1][1] - edge[0][1]) / length
  const tx = (than[1][0] - than[0][0]) / length
  const ty = (than[1][1] - than[0][1]) / length
  return dx > tx || (dx === tx && dy > ty)
}

function signedArea(points: readonly Pt[]): number {
  let sum = 0
  points.forEach((p, i) => {
    const q = points[(i + 1) % points.length]!
    sum += p[0] * q[1] - q[0] * p[1]
  })
  return sum / 2
}

function same(a: Pt, b: Pt): boolean {
  return Math.abs(a[0] - b[0]) < 1e-9 && Math.abs(a[1] - b[1]) < 1e-9
}

/** Equal bays as close to `width` as the run allows. */
export function bayCount(length: number, width: number): number {
  return Math.max(1, Math.min(MAX_BAYS, Math.floor(length / width + 0.5)))
}

/** Each level's bottom from the rack's base, and the rack's height. */
export function levelBottoms(heights: readonly number[]): { bottoms: number[]; height: number } {
  const bottoms: number[] = []
  let top = 0
  for (const height of heights) {
    bottoms.push(round(top, 3))
    top += height
  }
  return { bottoms, height: round(top, 3) }
}

/** The site point `u` metres along a run and `v` metres to its left. */
export function at(run: Run | RackStructure, u: number, v: number): [number, number] {
  const [ux, uy] = [Math.cos(run.theta), Math.sin(run.theta)]
  return [run.origin[0] + ux * u - uy * v, run.origin[1] + uy * u + ux * v]
}

/** A run's rectangle, counter-clockwise from its origin. */
export function corners(run: Run | RackStructure): [number, number][] {
  return [
    at(run, 0, 0),
    at(run, run.length, 0),
    at(run, run.length, run.depth),
    at(run, 0, run.depth),
  ]
}

/** For the plan: the lines between bays, and the spine of a double-sided rack. */
export function bayLines(structure: RackStructure): [Pt, Pt][] {
  const width = structure.length / structure.bays
  const lines: [Pt, Pt][] = []
  for (let bay = 1; bay < structure.bays; bay++)
    lines.push([at(structure, bay * width, 0), at(structure, bay * width, structure.depth)])
  if (structure.sides === 2)
    lines.push([
      at(structure, 0, structure.depth / 2),
      at(structure, structure.length, structure.depth / 2),
    ])
  return lines
}

/** A primitive's structure, if it is a structured rack's. */
export function rackStructure(properties: Record<string, unknown>): RackStructure | null {
  const s = properties.structure as Partial<RackStructure> | undefined
  if (!s || typeof s !== 'object') return null
  const positive = (n: unknown) => typeof n === 'number' && Number.isFinite(n) && n > 0
  const ok =
    (s.type === 'pallet' || s.type === 'shelving') &&
    Array.isArray(s.origin) &&
    s.origin.length === 2 &&
    s.origin.every((n) => typeof n === 'number' && Number.isFinite(n)) &&
    typeof s.theta === 'number' &&
    Number.isFinite(s.theta) &&
    positive(s.length) &&
    positive(s.depth) &&
    Number.isInteger(s.bays) &&
    positive(s.bays) &&
    Number.isInteger(s.slots) &&
    positive(s.slots) &&
    (s.sides === 1 || s.sides === 2) &&
    Array.isArray(s.levels) &&
    s.levels.length > 0 &&
    s.levels.every((n) => typeof n === 'number' && Number.isFinite(n) && n >= 0) &&
    (s.codes === undefined ||
      (Array.isArray(s.codes) && s.codes.every((c) => typeof c === 'string')))
  return ok ? ({ ...s, codes: s.codes ?? [] } as RackStructure) : null
}

/** What makes a sketch rack structured: its own settings (ADR-0040). */
export interface RackLayout {
  type: RackStructure['type']
  bayWidth: number
  slots: number
  sides: 1 | 2
  /** One height per level, from the bottom. */
  heights: number[]
}

/**
 * A sketch rack's layout, if it is structured (any of `type`, `bay_width`,
 * `slots_per_bay`, `level_heights`, `double_sided`), as the generator reads the
 * shape's properties; `levels` × `level_height` give the heights otherwise.
 */
export function layoutOf(p: Record<string, unknown>): RackLayout | null {
  // As the generator: a setting it would ignore (and warn about) does not count.
  const type = p.type === 'pallet' || p.type === 'shelving' ? p.type : null
  const width = Number(p.bay_width) > 0 ? Number(p.bay_width) : null
  const slots = Number(p.slots_per_bay)
  const count = Number.isInteger(slots) && slots >= 1 && slots <= MAX_SLOTS ? slots : null
  const heights = heightsOf(p.level_heights)
  const flag = String(p.double_sided ?? '').toLowerCase()
  const sides = TRUE.includes(flag) ? 2 : FALSE.includes(flag) ? 1 : null
  if (type === null && width === null && count === null && heights === null && sides === null)
    return null
  const levels = Math.max(1, Math.round(Number(p.levels) || 1))
  const levelHeight = Number(p.level_height) > 0 ? Number(p.level_height) : 1.5
  return {
    type: type ?? 'pallet',
    bayWidth: width ?? BAY_WIDTHS[type ?? 'pallet'],
    slots: count ?? 1,
    sides: sides ?? 1,
    heights: heights ?? Array.from({ length: levels }, () => levelHeight),
  }
}

const TRUE = ['true', 'yes', '1', 'on']
const FALSE = ['false', 'no', '0', 'off']

/** Level heights from a list, or a string like `1.5, 1.2 1.2`; `null` when not usable. */
export function heightsOf(value: unknown): number[] | null {
  const items = typeof value === 'string' ? value.trim().split(/[\s,;]+/) : value
  if (!Array.isArray(items)) return null
  const heights = items.filter((item) => item !== '').map(Number)
  if (heights.length < 1 || heights.length > MAX_LEVELS) return null
  return heights.every((h) => Number.isFinite(h) && h > 0) ? heights : null
}

/** A structure from a run and a layout, as the server makes it. */
export function structureOf(run: Run, layout: RackLayout): RackStructure {
  const { bottoms } = levelBottoms(layout.heights)
  return {
    type: layout.type,
    origin: run.origin,
    theta: run.theta,
    length: run.length,
    depth: run.depth,
    bays: bayCount(run.length, layout.bayWidth),
    slots: layout.slots,
    sides: layout.sides,
    levels: bottoms as RackStructure['levels'],
    codes: [],
  }
}

// --- location codes ------------------------------------------------------------------------

export type Numbering = 'forward' | 'reverse' | 'serpentine'

/** Characters of a location code. */
export const MAX_CODE = 64
/** `column` and `bay` are the same number. */
export const PARTS = ['aisle', 'rack', 'column', 'bay', 'level', 'slot', 'side'] as const

export interface Part {
  name: (typeof PARTS)[number]
  spec: string
  optional: boolean
}

const PART = /\{([a-z]+)(?::([^{}?]*))?(\?)?\}/g
const SPEC = /^(?:0[1-9]|[Aa])?$/
const POSITION = /^\s*(\d+)\/(\d+)\/(\d+)(?:\/([12]))?\s*=(.*)$/

export class PatternError extends Error {}

/** A code pattern as literal text and parts; throws `PatternError` saying what is wrong. */
export function parsePattern(pattern: string): (string | Part)[] {
  if (!pattern.trim()) throw new PatternError(texts().patternEmpty())
  const pieces: (string | Part)[] = []
  let at = 0
  for (const match of pattern.matchAll(PART)) {
    pieces.push(pattern.slice(at, match.index))
    const [, name = '', spec = '', optional] = match
    if (!(PARTS as readonly string[]).includes(name))
      throw new PatternError(texts().patternUnknownPart(name, PARTS.join(', ')))
    if (!SPEC.test(spec)) throw new PatternError(texts().patternFormat(`{${name}:${spec}}`))
    pieces.push({ name: name as Part['name'], spec, optional: optional === '?' })
    at = match.index + match[0].length
  }
  pieces.push(pattern.slice(at))
  const literal = pieces.filter((p): p is string => typeof p === 'string').join('')
  if (literal.includes('{') || literal.includes('}')) throw new PatternError(texts().patternBrace())
  if (!pieces.some((p) => typeof p !== 'string')) throw new PatternError(texts().patternNoPart())
  return pieces.filter((p) => p !== '')
}

/** A position's key: bay, level, slot and side, counted from 1 from the run's start. */
export type Position = `${number}/${number}/${number}/${number}`

/**
 * Codes set by hand: `bay/level/slot[/side]=code` items (a list, or one string with `;`
 * or new lines between them); an empty code is a slot without a location.
 */
export function parsePositions(value: unknown): {
  positions: Map<Position, string>
  problems: string[]
} {
  const positions = new Map<Position, string>()
  const problems: string[] = []
  const items = typeof value === 'string' ? value.split(/[;\n]/) : value
  if (!Array.isArray(items)) {
    if (value !== undefined && value !== null && value !== '')
      problems.push(texts().codesNotList(JSON.stringify(value)))
    return { positions, problems }
  }
  for (const item of items) {
    if (typeof item !== 'string' || !item.trim()) continue
    const match = POSITION.exec(item)
    const code = match ? match[5]!.trim() : ''
    // Printable only, as Python's `str.isprintable`: no control or separator but spaces.
    if (!match || code.length > MAX_CODE || /[\p{C}\p{Zl}\p{Zp}]/u.test(code)) {
      problems.push(texts().codeNotSlot(item))
      continue
    }
    positions.set(`${+match[1]!}/${+match[2]!}/${+match[3]!}/${+(match[4] ?? 1)}`, code)
  }
  return { positions, problems }
}

/** How a rack's slots are numbered and named. */
export interface CodeSettings {
  pattern: string
  aisle: string
  /** Side B's aisle: the other side of a double-sided rack faces another aisle. */
  aisleB: string | null
  numbering: Numbering
  firstColumn: number
  columnStep: number
  firstLevel: number
  firstSlot: number
  positions: Map<Position, string>
}

/** Where a slot's code is in `structure.codes`; all counted from 0 from the run's start. */
export function slotIndex(
  s: Pick<RackStructure, 'bays' | 'levels' | 'slots'>,
  bay: number,
  level: number,
  slot: number,
  side: number,
): number {
  return ((side * s.bays + bay) * s.levels.length + level) * s.slots + slot
}

/**
 * Every slot's code (in `slotIndex` order) and what is wrong with them. A centre line's
 * runs are one row: `start` bays come before this run, of `total`. Throws `PatternError`.
 */
export function locationCodes(
  structure: Pick<RackStructure, 'bays' | 'levels' | 'slots' | 'sides'>,
  settings: CodeSettings,
  rack: string,
  start = 0,
  total?: number,
): { codes: string[]; problems: string[] } {
  const pieces = parsePattern(settings.pattern)
  const { bays, slots, sides } = structure
  const levels = structure.levels.length
  const all = total || bays
  const counts: Record<string, number> = {
    column: all,
    bay: all,
    level: levels,
    slot: slots,
    side: sides,
  }
  const codes: string[] = []
  const problems: string[] = []
  for (let side = 0; side < sides; side++) {
    const backwards =
      (settings.numbering === 'reverse') !== (settings.numbering === 'serpentine' && side === 1)
    const aisle = side === 0 ? settings.aisle : settings.aisleB || settings.aisle
    for (let bay = 0; bay < bays; bay++) {
      let column = backwards ? all - start - 1 - bay : start + bay
      if (settings.numbering === 'serpentine' && side === 1) column += all
      for (let level = 0; level < levels; level++)
        for (let slot = 0; slot < slots; slot++) {
          const number = settings.firstColumn + settings.columnStep * column
          const values: Record<string, number | string> = {
            aisle,
            rack,
            column: number,
            bay: number,
            level: settings.firstLevel + level,
            slot: settings.firstSlot + (backwards ? slots - 1 - slot : slot),
            side: side + 1,
          }
          codes.push(codeOf(pieces, values, counts))
        }
    }
  }
  for (const [key, code] of settings.positions) {
    const [bay, level, slot, side] = key.split('/').map(Number) as [number, number, number, number]
    if (!(start < bay && bay <= start + bays)) continue
    if (!(level >= 1 && level <= levels && slot >= 1 && slot <= slots && side <= sides)) {
      problems.push(texts().codeNoSlot(key, code))
      continue
    }
    codes[slotIndex(structure, bay - 1 - start, level - 1, slot - 1, side - 1)] = code
  }
  codes.forEach((code, index) => {
    if (code.length > MAX_CODE) {
      problems.push(texts().codeTooLong(code.slice(0, 20), MAX_CODE))
      codes[index] = ''
    }
  })
  const seen = new Map<string, number>()
  for (const code of codes) if (code) seen.set(code, (seen.get(code) ?? 0) + 1)
  const repeated = [...seen].filter(([, n]) => n > 1).map(([code]) => code)
  repeated.sort()
  if (repeated.length) {
    const shown = repeated
      .slice(0, 3)
      .map((code) => `'${code}'`)
      .join(', ')
    problems.push(texts().codesShared(shown, Math.max(0, repeated.length - 3)))
  }
  return { codes, problems }
}

function codeOf(
  pieces: readonly (string | Part)[],
  values: Record<string, number | string>,
  counts: Record<string, number>,
): string {
  let text = ''
  for (const piece of pieces) {
    if (typeof piece === 'string') {
      text += piece
      continue
    }
    const value = values[piece.name]!
    if (piece.optional && ((counts[piece.name] ?? 2) === 1 || value === '')) continue
    text += formatPart(value, piece.spec)
  }
  return text
}

/** A part's value as its format says: `0N` zero-padded, `A` or `a` letters (1 is A). */
export function formatPart(value: number | string, spec: string): string {
  if (spec === 'A' || spec === 'a') {
    let number = typeof value === 'number' ? value : /^\d+$/.test(value) ? Number(value) : null
    if (number === null || number < 1) return String(value)
    let letters = ''
    while (number) {
      const rest = (number - 1) % 26
      number = Math.floor((number - 1) / 26)
      letters = String.fromCharCode(65 + rest) + letters
    }
    return spec === 'A' ? letters : letters.toLowerCase()
  }
  if (spec) {
    // Zeros after a sign, as Python's `zfill`.
    const text = String(value)
    const sign = /^[+-]/.test(text) ? text[0]! : ''
    return sign + text.slice(sign.length).padStart(Number(spec) - sign.length, '0')
  }
  return String(value)
}

/**
 * A sketch rack's code settings, as the generator reads the shape's properties; `null`
 * without a pattern. The generator's warnings come with the server's build.
 */
export function codeSettingsOf(p: Record<string, unknown>): CodeSettings | null {
  const text = (key: string): string | null => {
    const value = p[key]
    if (value === undefined || value === null || value === '') return null
    return String(value)
  }
  const pattern = text('code_pattern')
  if (pattern === null) return null
  const integer = (key: string, min = -Infinity) => {
    const value = Number(p[key] ?? 1)
    return Number.isInteger(value) && value >= min ? value : 1
  }
  const numbering = ['forward', 'reverse', 'serpentine'].includes(String(p.numbering))
    ? (p.numbering as Numbering)
    : 'forward'
  return {
    pattern,
    aisle: text('aisle') ?? '',
    aisleB: text('aisle_b'),
    numbering,
    firstColumn: integer('first_column'),
    columnStep: integer('column_step', 1),
    firstLevel: integer('first_level'),
    firstSlot: integer('first_slot'),
    positions: parsePositions(p.codes).positions,
  }
}
