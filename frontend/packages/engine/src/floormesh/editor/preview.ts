/**
 * A live look at the sketch while it is edited: its items as scene primitives,
 * built on the client like the built-in generators would (floor, building, zone, wall,
 * rack, tray, location, fixture, doors and windows, passthrough): openings do not cut
 * their walls here. The server's build stays the reference, with
 * the exact geometry and the warnings. This only keeps the drawing responsive.
 */

import type { FloorScene, Primitive, Style, WallType } from '@floormesh/contracts'
import type { EditorDocument, EditorItem } from './document'
import { offsetPath, openRing, signedArea, type Pt } from '../../core/editor/geometry'
import { ringsOf } from './shapes'
import { resolveWalls, type LineSide, type WallLine, type WallRun } from './walls'
import { bulgesOf, curvedGeometry, curvedValues, lineOf } from './arcs'
import { heightsOf } from './heights'
import { labelPoint } from './labels'
import { shaftParts } from './shafts'
import {
  axisOf,
  rampLayout,
  RISER_MAX,
  SLOPE_MAX,
  stairsLayout,
  stairsOutline,
  type StairsSide,
} from './stairs'
import {
  codeSettingsOf,
  corners,
  layoutOf,
  levelBottoms,
  locationCodes,
  PatternError,
  runOfRing,
  runOfSegment,
  structureOf,
  type RackLayout,
  type Run,
} from '../racks'

/** The same colours and stacking as `floormesh.mapping.generators.builtin`. */
const ZONE_COLORS: Record<string, string> = {
  danger: '#e24b4a',
  walkway: '#8fb996',
  amenity: '#b58fd1',
  picking: '#2f9e6e',
  charging: '#3b7dd8',
  storage: '#b8860b',
  office: '#8a63d2',
  agv: '#f08c00',
  robot: '#1098ad',
  room: '#5c6370',
}
const FLOOR_COLOR = '#e8e6e1'
/** A building's areas outside its walls, by use (`FLOOR_USES`, in `contracts/presets.json`). */
export const FLOOR_USES: Record<string, { color: string; pattern: Style['pattern'] }> = {
  lawn: { color: '#8db86b', pattern: 'grass' },
  courtyard: { color: '#d8d3c6', pattern: null },
  yard: { color: '#c4c3be', pattern: null },
  dock: { color: '#cbc3b2', pattern: null },
  parking: { color: '#b9bab6', pattern: null },
}
const COLOR = /^#[0-9A-Fa-f]{6}$/
const DEFAULT_ZONE_COLOR = '#8a8f98'
/** A wall's own `kind` (`column` for pillars), as the server allows it. */
const KIND = /^[a-z][a-z0-9_-]{0,63}$/
const ORDER = {
  floor: 0,
  line: 5,
  zone: 10,
  location: 12,
  rack: 20,
  vertical: 15,
  wall: 30,
  opening: 32,
  tray: 35,
  fixture: 40,
}

/** The defaults of `floormesh.mapping.generators.openings`, by generator. */
export const OPENINGS: Record<
  string,
  {
    kind: string
    width: number
    height: number
    sill: number
    leaves: number
    motion: 'swing' | 'slide' | 'roll' | 'tilt'
    leaf: number
    /** A leaf's panels when it does not say (a sectional door's sections). */
    panels?: number
    color: string
  }
> = {
  door: {
    kind: 'door',
    width: 0.9,
    height: 2.1,
    sill: 0,
    leaves: 1,
    motion: 'swing',
    leaf: 0.05,
    color: '#b08d57',
  },
  gate: {
    kind: 'gate',
    width: 4,
    height: 1.8,
    sill: 0,
    leaves: 1,
    motion: 'slide',
    leaf: 0.06,
    color: '#5d6773',
  },
  'sectional-door': {
    kind: 'sectional_door',
    width: 4,
    height: 4,
    sill: 0,
    leaves: 1,
    motion: 'roll',
    leaf: 0.04,
    panels: 5,
    color: '#8a939e',
  },
  window: {
    kind: 'window',
    width: 1.2,
    height: 1.2,
    sill: 1,
    leaves: 2,
    motion: 'swing',
    leaf: 0.04,
    color: '#9ec5e8',
  },
}

const style = (s: Partial<Style>): Style => ({
  fill: null,
  stroke: null,
  stroke_width: null,
  opacity: 1,
  pattern: null,
  ...s,
})

const TRUE = ['true', 'yes', '1', 'on']
const FALSE = ['false', 'no', '0', 'off']

/** A yes or no as the generators read it (`_flag`): a boolean, or `true`/`yes`/`1`... */
function flag(value: unknown): boolean {
  return said(value) === true
}

/** A yes, a no, or nothing said (`undefined`), as the generators' `_flag`. */
function said(value: unknown): boolean | undefined {
  if (typeof value === 'boolean') return value
  const text = String(value ?? '')
    .trim()
    .toLowerCase()
  return TRUE.includes(text) ? true : FALSE.includes(text) ? false : undefined
}

function number(value: unknown, fallback: number): number {
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(n) && value !== null && value !== '' ? n : fallback
}

/** What a sketch's primitives depend on besides the sketch. */
export interface PreviewOptions {
  /** Metres up to the floor above (`storeyHeight`), for walls drawn `to_storey`. */
  storeyHeight?: number | null
  /** The map's kinds of walls, built in and its own, by id (ADR-0062). */
  wallTypes?: ReadonlyMap<string, WallType>
  /** The map's floors, for how high stairs climb to the floor they reach (ADR-0064). */
  floors?: readonly { id: string; elevation: number }[]
  /** The floor drawn, for the Stairs tool's count. */
  floor?: string
}

/** The width of stairs, and of a ramp, that do not say, as the server's `WIDTHS`. */
export const STAIRS_WIDTH = 1.2
const RAMP_WIDTH = 1.5

/**
 * How high stairs on `floor` climb: up to the floor they name (`to`), else the next floor up,
 * as the build's `gather` says; `null` when that floor is unknown or not above.
 */
export function riseOf(
  floors: PreviewOptions['floors'],
  floor: string,
  to?: unknown,
): number | null {
  const own = floors?.find((f) => f.id === floor)
  if (!floors || !own) return null
  const reached =
    typeof to === 'string' && to
      ? floors.find((f) => f.id === to)
      : [...floors]
          .filter((f) => f.elevation > own.elevation)
          .sort((a, b) => a.elevation - b.elevation)[0]
  const rise = reached ? reached.elevation - own.elevation : 0
  return rise > 0 ? rise : null
}

export function sketchPrimitives(
  document: EditorDocument,
  floor: string,
  options: PreviewOptions = {},
): Primitive[] {
  const joined = joinedWalls(document, options)
  return document.ids().flatMap((id) => {
    const item = document.get(id)
    if (!item) return []
    const runs = joined.get(id) ?? ownRuns(item, options)
    return runs ? runPrimitives(item, runs, floor, options) : primitivesOf(item, floor, options)
  })
}

/** The runs of a wall that meets no other, when its segments say their own heights: joined
 * to one another only, as the build builds it. */
function ownRuns(item: EditorItem, options: PreviewOptions): WallRun[] | undefined {
  const p = item.properties
  if (p.generator !== 'wall' || p.mode === 'solid' || !heightsOf(item)) return undefined
  const line = wallLine(item, options)
  return line ? resolveWalls([line]).get(item.id) : undefined
}

/** Whether an item is a wall drawn to meet the walls it touches (ADR-0062): one of a
 * building, or marked `join`, as the build's `joins`. */
export function joins(item: EditorItem): boolean {
  const p = item.properties
  return (
    p.generator === 'wall' &&
    item.geometry.type !== 'Point' &&
    p.mode !== 'solid' &&
    (Boolean(p.building) || flag(p.join))
  )
}

/** The runs of the sketch's walls that meet, by item: joined as the build joins them. */
function joinedWalls(document: EditorDocument, options: PreviewOptions): Map<string, WallRun[]> {
  const lines: WallLine[] = []
  for (const id of document.ids()) {
    const item = document.get(id)
    const line = item && joins(item) ? wallLine(item, options) : null
    if (line) lines.push(line)
  }
  return lines.length ? resolveWalls(lines) : new Map()
}

/** A wall's line to join, its arcs as chords, each segment's top when they differ. */
function wallLine(item: EditorItem, options: PreviewOptions): WallLine | null {
  const p = item.properties
  const drawn = lineOf(item)
  if (!drawn) return null
  const rings = ringsOf(curvedGeometry(item))
  const { height, baseZ, thickness } = wallValues(p, options)
  let side: LineSide = p.side === 'left' || p.side === 'right' ? p.side : 'axis'
  let points = rings[0]!
  const closed = drawn.closed
  if (closed) {
    points = openRing(points)
    const inside: LineSide = signedArea(points) > 0 ? 'left' : 'right'
    const outside: LineSide = inside === 'left' ? 'right' : 'left'
    side = p.side === 'inside' ? inside : p.side === 'outside' ? outside : 'axis'
  }
  const heights = heightsOf(item)
  const tops = heights
    ? curvedValues(
        heights.map((h) => baseZ + (h ?? height)),
        drawn.points,
        bulgesOf(item),
        closed,
      )
    : null
  return { key: item.id, points, thickness, side, closed, top: baseZ + height, tops }
}

/** A wall's height as built: its own, else its type's, else 3 m; up to the floor above when
 * it, or its type, says so (`upToStorey`). What its segments' `null` heights stand for. */
export function builtWall(
  item: EditorItem,
  options: PreviewOptions = {},
): { height: number; upToStorey: boolean; thickness: number; offsets: [number, number] } {
  const { height, upToStorey, thickness } = wallValues(item.properties, options)
  // How far its left and right faces stand from its line as drawn (its `side`).
  let side = item.properties.side
  if (item.geometry.type === 'Polygon' && (side === 'inside' || side === 'outside')) {
    const inside = signedArea(openRing(ringsOf(item.geometry)[0]!)) > 0 ? 'left' : 'right'
    side = side === 'inside' ? inside : inside === 'left' ? 'right' : 'left'
  }
  const offsets: [number, number] =
    side === 'left'
      ? [thickness, 0]
      : side === 'right'
        ? [0, thickness]
        : [thickness / 2, thickness / 2]
  return { height, upToStorey, thickness, offsets }
}

/** A wall as built: its own values, else its type's, else the built-in generator's; its
 * height from its base, up to the floor above when it, or its type, says so. */
function wallValues(p: Record<string, unknown>, options: PreviewOptions) {
  const type = typeof p.type === 'string' ? options.wallTypes?.get(p.type) : undefined
  const baseZ = Math.max(0, number(p.base_z, 0))
  let height = number(p.height, type?.height ?? 3)
  const storey = options.storeyHeight
  const reaching = p.to_storey === undefined ? (type?.to_storey ?? false) : flag(p.to_storey)
  const upToStorey = Boolean(reaching) && typeof storey === 'number' && storey > baseZ
  if (upToStorey) height = storey - baseZ
  const thickness = number(p.thickness, type?.thickness ?? 0.2)
  return {
    height,
    upToStorey,
    baseZ,
    thickness,
    color: type?.color ?? '#3a4049',
    opacity: type?.opacity ?? 1,
    shown: shownOf(p, type),
  }
}

/** What a wall's volumes say of it and its type, as the build's (iteration 19): `type`,
 * whether it is never cut down or always low (its own word, else its type's; both, the
 * one it says itself, or never cut down), its finish and on which faces. */
function shownOf(p: Record<string, unknown>, type: WallType | undefined): Record<string, unknown> {
  const keepOwn = said(p.keep_whole)
  const lowOwn = said(p.always_low)
  let keep = keepOwn ?? Boolean(type?.keep_whole)
  let low = lowOwn ?? Boolean(type?.always_low)
  if (keep && low) {
    if (lowOwn && keepOwn === undefined) keep = false
    else low = false
  }
  const shown: Record<string, unknown> = {}
  if (type) shown.type = type.id
  if (keep) shown.keep_whole = true
  if (low) shown.always_low = true
  if (type?.finish) {
    shown.finish = type.finish
    shown.finish_on = p.finish_on === 'left' || p.finish_on === 'right' ? p.finish_on : 'both'
  }
  return shown
}

/** A wall that meets others as its runs: the first with its id, then `<id>:r2`... */
function runPrimitives(
  item: EditorItem,
  runs: readonly WallRun[],
  floor: string,
  options: PreviewOptions,
): Primitive[] {
  const p = item.properties
  const { baseZ, thickness, color, opacity, shown } = wallValues(p, options)
  const kind = typeof p.kind === 'string' && KIND.test(p.kind) ? p.kind : 'wall'
  return runs.map((run, n) => ({
    id: n === 0 ? item.id : `${item.id}:r${n + 1}`,
    floor,
    layer: p.layer,
    tags: [],
    kind,
    type: 'extrusion',
    shape: run.ring as never,
    holes: [],
    base_z: baseZ,
    height: Math.round((run.top - baseZ) * 1e9) / 1e9, // its segment's, to the nanometre
    style: style({ fill: color, opacity }),
    draw_order: ORDER.wall,
    properties: {
      thickness,
      ...(p.side && p.side !== 'axis' ? { side: String(p.side) } : {}),
      ...shown,
      wall: item.id,
      line: [run.start, run.end] as never,
      ...(p.building ? { building: String(p.building) } : {}),
    },
  }))
}

/** A scene of the sketch alone, for `Engine.setOverlayScene`. */
export function sketchScene(
  document: EditorDocument,
  base: FloorScene,
  options: PreviewOptions = {},
): FloorScene {
  return { ...base, primitives: sketchPrimitives(document, base.floor.id, options) }
}

/**
 * How high a floor's storey is, as `SiteManifest.storey_height` says: its own `height`,
 * else the gap to the next floor up; `null` for a top floor that does not say.
 */
export function storeyHeight(
  floors: readonly { id?: unknown; elevation?: unknown; height?: unknown }[],
  floor: string,
): number | null {
  const own = floors.find((f) => f.id === floor)
  if (!own) return null
  if (typeof own.height === 'number' && own.height > 0) return own.height
  const elevation = number(own.elevation, 0)
  const above = floors.map((f) => number(f.elevation, 0)).filter((e) => e > elevation)
  return above.length ? Math.min(...above) - elevation : null
}

/** One sketch item's primitives, as the built-in generators would make them. */
export function primitivesOf(
  item: EditorItem,
  floor: string,
  options: PreviewOptions = {},
): Primitive[] {
  const p = item.properties
  const base = { id: item.id, floor, layer: p.layer, tags: [], properties: {} }
  const g = item.geometry
  const rings = ringsOf(curvedGeometry(item)) // a wall's arcs as chords
  const polygon = (kind: string, s: Style, order: number): Primitive => ({
    ...base,
    kind,
    type: 'polygon',
    shape: openRing(rings[0]!) as never,
    holes: rings.slice(1).map((r) => openRing(r)) as never,
    style: s,
    draw_order: order,
  })
  const line = (
    kind: string,
    points: Pt[],
    width: number,
    s: Style,
    order: number,
    closed = false,
    properties: Record<string, unknown> = {},
  ): Primitive => ({
    ...base,
    kind,
    type: 'polyline',
    points: points as never,
    width,
    closed,
    style: s,
    draw_order: order,
    properties,
  })
  /** A volume: drawn as an area in 2D, extruded from `bottom` in 3D. */
  const extrusion = (
    kind: string,
    s: Style,
    order: number,
    bottom: number,
    height: number,
    properties: Record<string, unknown> = {},
  ): Primitive => ({
    ...base,
    kind,
    type: 'extrusion',
    shape: openRing(rings[0]!) as never,
    holes: rings.slice(1).map((r) => openRing(r)) as never,
    base_z: bottom,
    height,
    style: s,
    draw_order: order,
    properties,
  })
  const baseZ = Math.max(0, number(p.base_z, 0))

  switch (p.generator) {
    case 'ignore':
      return []
    case 'floor': {
      // A building's area outside its walls (ADR-0062): coloured after its use.
      if (g.type !== 'Polygon') return []
      const use = String(p.use ?? '')
        .trim()
        .toLowerCase()
      const known = FLOOR_USES[use]
      const color =
        typeof p.color === 'string' && COLOR.test(p.color) ? p.color.toLowerCase() : null
      const s = style({
        fill: color ?? known?.color ?? FLOOR_COLOR,
        pattern: known?.pattern ?? null,
      })
      const belongs: Record<string, string> = Object.fromEntries(
        (['name', 'building'] as const)
          .filter((key) => p[key] !== undefined && p[key] !== null && p[key] !== '')
          .map((key) => [key, String(p[key])]),
      )
      // A plain floor keeps no name, as before ADR-0062.
      if (!use && belongs.building === undefined) delete belongs.name
      return [
        {
          ...polygon('floor', s, ORDER.floor),
          properties: { ...(use ? { use } : {}), ...belongs },
        },
      ]
    }
    case 'stairs': {
      // Stairs (ADR-0064): the area they take up, their steps worked out as the build does.
      if (g.type !== 'LineString') return []
      const points = rings[0]!
      const given = number(p.width, STAIRS_WIDTH)
      const width = given > 0 ? given : STAIRS_WIDTH
      const side: StairsSide = p.side === 'left' || p.side === 'right' ? p.side : 'axis'
      const shape = stairsOutline(points, width, side)
      if (!shape) return []
      const rise = riseOf(options.floors, floor, p.to)
      const riserMax = number(p.riser_max, RISER_MAX)
      const found = rise ? stairsLayout(points, width, side, rise, riserMax) : null
      const axis = axisOf(points, width, side)
      const steps = found && {
        rise,
        risers: found.risers,
        riser: found.riser,
        going: found.going,
        flights: found.flights,
        landings: found.landings,
        ends: found.ends,
        steep: found.steep,
        ...(found.length === null ? {} : { length: found.length }),
      }
      return [
        {
          ...base,
          kind: 'stairs',
          type: 'polygon',
          shape: shape as never,
          holes: [],
          style: style({ fill: '#d9d4ca', stroke: '#5d6773', stroke_width: 0.03 }),
          draw_order: ORDER.vertical,
          properties: { width, side, ...(axis ? { axis } : {}), ...steps } as never,
        },
      ]
    }
    case 'ramp': {
      // A ramp (ADR-0064): the area it takes up, its slope worked out as the build does.
      if (g.type !== 'LineString') return []
      const points = rings[0]!
      const given = number(p.width, RAMP_WIDTH)
      const width = given > 0 ? given : RAMP_WIDTH
      const side: StairsSide = p.side === 'left' || p.side === 'right' ? p.side : 'axis'
      const shape = stairsOutline(points, width, side)
      if (!shape) return []
      const rise = riseOf(options.floors, floor, p.to)
      const steepest = number(p.max_slope, SLOPE_MAX)
      const maxSlope = steepest > 0 && steepest <= 1 ? steepest : SLOPE_MAX
      const found = rise ? rampLayout(points, width, side, rise, maxSlope) : null
      const axis = axisOf(points, width, side)
      const slopes = found && {
        rise,
        slope: found.slope,
        runs: found.runs,
        landings: found.landings,
        ends: found.ends,
        steep: found.steep,
        ...(found.length === null ? {} : { length: found.length }),
        ...(maxSlope === SLOPE_MAX ? {} : { max_slope: maxSlope }),
      }
      return [
        {
          ...base,
          kind: 'ramp',
          type: 'polygon',
          shape: shape as never,
          holes: [],
          style: style({ fill: '#d6d9cf', stroke: '#5d6773', stroke_width: 0.03 }),
          draw_order: ORDER.vertical,
          properties: { width, side, ...(axis ? { axis } : {}), ...slopes } as never,
        },
      ]
    }
    case 'elevator': {
      // An elevator's shaft (ADR-0064): its pit, and its walls and landing door as built.
      if (g.type !== 'Polygon') return []
      const pit = polygon('elevator', style({ fill: '#cfd6de', stroke: '#5d6773' }), ORDER.vertical)
      const corners = openRing(rings[0]!)
      const storey = options.storeyHeight && options.storeyHeight > 0 ? options.storeyHeight : 3
      return [pit, ...shaftParts(item.id, p.layer, p, corners, floor, storey)]
    }
    case 'building': {
      // A building (ADR-0062): the floor its walls close, with its name and number.
      if (g.type !== 'Polygon') return []
      const named = Object.fromEntries(
        (['name', 'number'] as const)
          .filter((key) => p[key] !== undefined && p[key] !== null && p[key] !== '')
          .map((key) => [key, String(p[key])]),
      )
      const floorOf = polygon('floor', style({ fill: FLOOR_COLOR }), ORDER.floor)
      return [{ ...floorOf, properties: { building: item.id, ...named } }]
    }
    case 'zone': {
      if (g.type !== 'Polygon') return []
      const type = String(p.type ?? 'zone').toLowerCase()
      const color = ZONE_COLORS[type] ?? DEFAULT_ZONE_COLOR
      // A building's room is an outline only, under the zones of use (ADR-0062).
      const s =
        type === 'room'
          ? style({ stroke: color, stroke_width: 0.05 })
          : style({ fill: color, stroke: color, stroke_width: 0.05, opacity: 0.3 })
      const zone = polygon('zone', s, ORDER.zone)
      // A room's label, its number and name, where it has the most room.
      const label =
        type === 'room'
          ? (['number', 'name'] as const)
              .flatMap((key) =>
                p[key] === undefined || p[key] === null || p[key] === '' ? [] : [String(p[key])],
              )
              .join(' ')
          : ''
      // A room's false ceiling, metres above its floor (iteration 19), drawn for its type.
      const ceiling = type === 'room' ? Number(p.ceiling) : NaN
      const high =
        Number.isFinite(ceiling) && ceiling > 0
          ? { type, ceiling: Math.round(ceiling * 1000) / 1000 }
          : {}
      if (!label) return [{ ...zone, properties: high }]
      const labelAt = labelPoint(rings)
      return [{ ...zone, properties: { type, label, label_at: labelAt, ...high } }]
    }
    case 'separation':
      // A line parting a building's rooms where no wall does (ADR-0062).
      return g.type === 'LineString'
        ? [line('separation', rings[0]!, 0.02, style({ stroke: '#8a8f98' }), ORDER.zone)]
        : []
    case 'wall': {
      if (g.type === 'Point') return []
      const { height, thickness, color, opacity, shown } = wallValues(p, options)
      const s = style({ stroke: color, opacity })
      if (g.type === 'Polygon' && p.mode === 'solid') {
        const kind = typeof p.kind === 'string' && KIND.test(p.kind) ? p.kind : 'wall'
        const solid = style({ fill: color, opacity })
        return [extrusion(kind, solid, ORDER.wall, baseZ, height, shown)]
      }
      const tall = { height, base_z: baseZ, ...shown }
      // A face on the line (`side`): the drawn line moved by half the thickness.
      if (g.type === 'Polygon') {
        const ring = openRing(rings[0]!)
        const inward = Math.sign(signedArea(ring)) * (thickness / 2)
        const shift = p.side === 'inside' ? inward : p.side === 'outside' ? -inward : 0
        const centre = shift ? openRing(offsetPath(ring, shift, true)) : ring
        return [line('wall', centre, thickness, s, ORDER.wall, true, tall)]
      }
      const shift = p.side === 'left' ? thickness / 2 : p.side === 'right' ? -thickness / 2 : 0
      const centre = shift ? offsetPath(rings[0]!, shift) : rings[0]!
      return [line('wall', centre, thickness, s, ORDER.wall, false, tall)]
    }
    case 'rack': {
      const s = style({ fill: '#8d99a6', stroke: '#5d6773', stroke_width: 0.05 })
      const layout = layoutOf(p)
      if (layout) return structuredRacks(item, floor, rings, layout, baseZ, number(p.depth, 1.1), s)
      const levels = Math.max(1, Math.round(number(p.levels, 1)))
      const levelHeight = number(p.level_height, 1.5) || 1.5
      const shelves = { levels, level_height: levelHeight }
      if (g.type === 'Polygon')
        return [extrusion('rack', s, ORDER.rack, baseZ, levels * levelHeight, shelves)]
      if (g.type === 'LineString')
        return [
          line(
            'rack',
            rings[0]!,
            number(p.depth, 1.1),
            style({ stroke: '#8d99a6' }),
            ORDER.rack,
            false,
            {
              height: levels * levelHeight,
              base_z: baseZ,
            },
          ),
        ]
      return []
    }
    case 'tray': {
      // A cable tray (ADR-0021): a box `width` wide and `height` deep, hung at `base_z`.
      if (g.type === 'Point') return []
      const hung = { height: number(p.height, 0.1), base_z: Math.max(0, number(p.base_z, 3)) }
      const s = style({ stroke: '#9a6b2f', opacity: 0.6 })
      const points = g.type === 'Polygon' ? openRing(rings[0]!) : rings[0]!
      return [line('tray', points, number(p.width, 0.3), s, ORDER.tray, g.type === 'Polygon', hung)]
    }
    case 'door':
    case 'gate':
    case 'sectional-door':
    case 'window': {
      // A door, gate or window (ADR-0022): jamb to jamb along a line, or a point.
      const d = OPENINGS[p.generator]!
      let center: Pt
      let width: number
      let theta: number
      if (g.type === 'LineString') {
        const [a, b] = [rings[0]![0]!, rings[0]![rings[0]!.length - 1]!]
        center = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]
        width = Math.hypot(b[0] - a[0], b[1] - a[1])
        theta = Math.atan2(b[1] - a[1], b[0] - a[0])
      } else if (g.type === 'Point') {
        center = [g.coordinates[0]!, g.coordinates[1]!]
        width = number(p.width, d.width)
        theta = (number(p.rotation, 0) * Math.PI) / 180
      } else return []
      if (width < 0.05) return []
      const sill = Math.max(0, number(p.sill, d.sill))
      const motions = ['swing', 'slide', 'roll', 'tilt', 'fold', 'pocket'] as const
      const motion = motions.find((m) => m === p.motion) ?? d.motion
      const count = (value: unknown, fallback: number, most: number) =>
        Math.min(most, Math.max(1, Math.trunc(number(value, fallback))))
      return [
        {
          ...base,
          kind: d.kind,
          type: 'opening',
          center: center as never,
          theta,
          width,
          depth: number(p.depth, 0.6),
          sill,
          head: sill + Math.max(0.05, number(p.height, d.height)),
          motion,
          leaves: number(p.leaves, d.leaves) >= 2 ? 2 : 1,
          hinge: p.hinge === 'right' ? 'right' : 'left',
          leaf: d.leaf,
          // A folding door's panels (4 when it does not say), a window's panes (ADR-0062).
          panels: count(p.panels, d.panels ?? (motion === 'fold' ? 4 : 1), 30),
          columns: count(p.columns, 1, 20),
          rows: count(p.rows, 1, 20),
          sources: [],
          timeout: number(p.timeout, 30),
          style: style({ fill: d.color, stroke: '#5d6773' }),
          draw_order: ORDER.opening,
        },
      ]
    }
    case 'fixture': {
      if (g.type !== 'Point' || !p.widget) return []
      const scale = number(p.scale, 1)
      return [
        {
          ...base,
          kind: 'fixture',
          type: 'model',
          ref: `widget:${p.widget}`,
          transform: {
            translation: [g.coordinates[0], g.coordinates[1], number(p.z, 0)],
            theta: (number(p.rotation, 0) * Math.PI) / 180,
            scale: [scale, scale, scale],
          },
          style: style({}),
          draw_order: ORDER.fixture,
        },
      ]
    }
    case 'location': {
      // A storage location drawn by hand (ADR-0040): an area, or a square `size` wide.
      const s = style({ fill: '#b8860b', stroke: '#b8860b', stroke_width: 0.03, opacity: 0.2 })
      const code = typeof p.code === 'string' ? p.code.trim() : ''
      const properties = {
        ...(code ? { code } : {}),
        ...(number(p.height, 0) > 0 ? { height: number(p.height, 0) } : {}),
        ...(baseZ > 0 ? { base_z: baseZ } : {}),
      }
      if (g.type === 'Polygon') return [{ ...polygon('location', s, ORDER.location), properties }]
      if (g.type !== 'Point') return []
      const half = (number(p.size, 1) > 0 ? number(p.size, 1) : 1) / 2
      const theta = (number(p.rotation, 0) * Math.PI) / 180
      const [cx, cy] = g.coordinates as [number, number]
      const corner = ([dx, dy]: [number, number]): [number, number] => [
        cx + dx * Math.cos(theta) - dy * Math.sin(theta),
        cy + dx * Math.sin(theta) + dy * Math.cos(theta),
      ]
      const square: [number, number][] = [
        [-half, -half],
        [half, -half],
        [half, half],
        [-half, half],
      ]
      return [
        {
          ...base,
          kind: 'location',
          type: 'polygon',
          shape: square.map(corner) as never,
          holes: [],
          style: s,
          draw_order: ORDER.location,
          properties,
        },
      ]
    }
    default: {
      // Passthrough, and features without a generator: outlines and lines as drawn.
      const s = style({ stroke: '#5d6773' })
      if (g.type === 'Polygon') return [polygon('shape', s, ORDER.line)]
      if (g.type === 'LineString') return [line('line', rings[0]!, 0, s, ORDER.line)]
      return []
    }
  }
}

/**
 * A structured rack (ADR-0040) as the generator makes it: one run per footprint (the
 * rectangle around it) or per segment of a centre line, the next ones `<id>-2`...
 */
function structuredRacks(
  item: EditorItem,
  floor: string,
  rings: readonly (readonly Pt[])[],
  layout: RackLayout,
  bottom: number,
  depth: number,
  s: Style,
): Primitive[] {
  const runs: Run[] = []
  if (item.geometry.type === 'Polygon') {
    const run = runOfRing(openRing(rings[0]!))
    if (run) runs.push(run)
  } else if (item.geometry.type === 'LineString') {
    const points = rings[0]!
    for (let i = 1; i < points.length; i++) {
      const run = runOfSegment(points[i - 1]!, points[i]!, depth)
      if (run) runs.push(run)
    }
  }
  const { height } = levelBottoms(layout.heights)
  const structures = runs.map((run) => structureOf(run, layout))
  const settings = codeSettingsOf(item.properties)
  const total = structures.reduce((sum, st) => sum + st.bays, 0)
  let start = 0
  return structures.map((structure, index) => {
    const id = index === 0 ? item.id : `${item.id}-${index + 1}`
    if (settings) {
      try {
        structure.codes = locationCodes(structure, settings, id, start, total).codes
      } catch (error) {
        if (!(error instanceof PatternError)) throw error // the build says what is wrong
      }
    }
    start += structure.bays
    return {
      id,
      floor,
      layer: item.properties.layer,
      tags: [],
      kind: 'rack',
      type: 'extrusion',
      shape: corners(runs[index]!) as never,
      holes: [],
      base_z: bottom,
      height,
      style: s,
      draw_order: ORDER.rack,
      properties: { levels: layout.heights.length, structure },
    }
  })
}
