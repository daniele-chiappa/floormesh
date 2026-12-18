/**
 * The editing vectors of `contracts/editing/`, which the server's `floormesh.editing`
 * passes too: what an agent changes through MCP comes out as the editor would make it.
 */
import { describe, expect, it } from 'vitest'

import type { FloorScene, Primitive, SketchFeature } from '@floormesh/contracts'

import arrange from '../../../../../../contracts/editing/arrange.json'
import convert from '../../../../../../contracts/editing/convert.json'
import ids from '../../../../../../contracts/editing/ids.json'
import offset from '../../../../../../contracts/editing/offset.json'
import racks from '../../../../../../contracts/editing/racks.json'
import walls from '../../../../../../contracts/editing/walls.json'
import arcs from '../../../../../../contracts/editing/arcs.json'
import labels from '../../../../../../contracts/editing/labels.json'
import buildings from '../../../../../../contracts/editing/buildings.json'
import openings from '../../../../../../contracts/editing/openings.json'
import doubleLines from '../../../../../../contracts/editing/double-lines.json'
import makeBuildings from '../../../../../../contracts/editing/make-building.json'
import stairs from '../../../../../../contracts/editing/stairs.json'
import ramps from '../../../../../../contracts/editing/ramps.json'
import { offsetPath, type Pt } from '../../core/editor/geometry'
import { duplicate, rackRow, rectangleOf, series } from '../editor/arrange'
import { convertTo, type ConvertOptions, type ConvertTarget } from '../editor/convert'
import { idPrefix, SketchModel, type EditorItem } from '../editor/document'
import { referenceItems } from '../editor/reference'
import { resolveWalls, type LineSide } from '../editor/walls'
import { arcPoints } from '../editor/arcs'
import { labelPoint } from '../editor/labels'
import { buildingGroup, buildingOf, moveBuilding } from '../editor/buildings'
import { followed, hostedBy } from '../editor/hosting'
import { doubleLineWalls } from '../editor/double-lines'
import { makeBuilding } from '../editor/network'
import { rampLayout, RISER_MAX, SLOPE_MAX, stairsLayout, type StairsSide } from '../editor/stairs'
import {
  bayCount,
  levelBottoms,
  locationCodes,
  parsePositions,
  runOfRing,
  runOfSegment,
  type CodeSettings,
  type Numbering,
} from '../racks'

/** Where `actual` and `expected` differ, numbers within a micrometre: the two languages'
 * floats (criterion 6). */
function differences(actual: unknown, expected: unknown, path = ''): string[] {
  if (typeof expected === 'number') {
    return typeof actual === 'number' && Math.abs(actual - expected) <= 1e-6
      ? []
      : [`${path}: ${String(actual)} != ${expected}`]
  }
  if (Array.isArray(expected)) {
    if (!Array.isArray(actual) || actual.length !== expected.length) {
      return [`${path}: ${JSON.stringify(actual)} != ${JSON.stringify(expected)}`]
    }
    return expected.flatMap((value, i) => differences(actual[i], value, `${path}[${i}]`))
  }
  if (expected && typeof expected === 'object') {
    const object = (actual ?? {}) as Record<string, unknown>
    const keys = [...new Set([...Object.keys(object), ...Object.keys(expected)])]
    return keys.flatMap((key) =>
      key in expected && key in object
        ? differences(object[key], (expected as Record<string, unknown>)[key], `${path}.${key}`)
        : [`${path}.${key}: only on one side`],
    )
  }
  return actual === expected ? [] : [`${path}: ${String(actual)} != ${String(expected)}`]
}

function sketchOf(taken: readonly string[]): SketchModel {
  return SketchModel.from({
    type: 'FeatureCollection',
    features: taken.map((id) => ({
      type: 'Feature',
      geometry: { type: 'Point', coordinates: [0, 0] },
      properties: { id, layer: 'items' },
    })),
  })
}

describe('ids of new features', () => {
  it.each(ids.prefixes)('a layer $layer gives $prefix', ({ layer, prefix }) => {
    expect(idPrefix(layer)).toBe(prefix)
  })

  it('takes a long run of dashes in its stride', () => {
    const dashes = '-'.repeat(200_000)
    expect(idPrefix(`${dashes}a${dashes}b${dashes}`)).toBe(`a${dashes}b`)
    expect(idPrefix(dashes)).toBe('item')
  })

  it.each(ids.new_ids)('$prefix: the first free is $id', (vector) => {
    const sketch = sketchOf(vector.sketch)
    sketch.reserve(vector.reserved)
    expect(sketch.newId(vector.prefix, new Set(vector.taken))).toBe(vector.id)
  })
})

describe('paths moved sideways', () => {
  it.each(offset.cases)('$about', (vector) => {
    const moved = offsetPath(vector.points as unknown as Pt[], vector.distance, vector.closed)
    expect(differences(moved, vector.moved)).toEqual([])
  })
})

describe('elements of the drawings converted', () => {
  it.each(convert.cases)('$primitive.id as a $target $options', (vector) => {
    const scene = {
      schema_version: 1,
      site: 's',
      floor: { id: 'C1', name: null, elevation: 0 },
      bounds: { min: [0, 0], max: [1, 1] },
      north: null,
      primitives: [vector.primitive as unknown as Primitive],
    } as unknown as FloorScene
    const [item] = referenceItems(scene)
    const { zone_type: zoneType, ...rest } = vector.options as Record<string, unknown>
    const options = { ...rest, ...(zoneType ? { zoneType } : {}) } as ConvertOptions
    const converted = item ? convertTo(item, vector.target as ConvertTarget, options) : null
    expect(differences(converted, vector.feature)).toEqual([])
  })
})

describe('copies and rows of racks', () => {
  type Options = Record<string, number | string | number[]>

  function sketch(): SketchModel {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: arrange.sketch.map((item) => ({
        type: 'Feature',
        geometry: item.geometry,
        properties: item.properties,
      })) as never,
    })
    model.reserve(arrange.drawings)
    return model
  }

  function copied(op: string, ids: string[], o: Options): unknown {
    const model = sketch()
    if (op === 'series') {
      const add = series(model, ids, {
        columns: o.columns as number,
        rows: (o.rows as number) ?? 1,
        columnStep: o.column_step as number,
        rowStep: (o.row_step as number) ?? 0,
        angle: (o.angle as number) ?? 0,
      })
      return { added: add?.items ?? [] }
    }
    if (op === 'duplicate') {
      return { added: duplicate(model, ids, o.offset as unknown as Pt)?.items ?? [] }
    }
    const along = (o.along as 'long' | 'short') ?? 'long'
    const row = rackRow(model, ids[0]!, {
      count: o.count as number,
      aisle: o.aisle as number,
      along,
    })
    if (!row) return { row: null }
    row.command.apply(model)
    const [kept, ...added] = row.ids.map((id) => model.get(id)) as EditorItem[]
    return { row: { kept, added } }
  }

  it.each(arrange.operations)('$about', (vector) => {
    const {
      about: _about,
      op,
      ids: wanted,
      options,
      ...expected
    } = vector as typeof vector & {
      added?: unknown
      row?: unknown
    }
    expect(differences(copied(op, wanted, options as unknown as Options), expected)).toEqual([])
  })

  it.each(arrange.rectangles)('a rectangle or not', (vector) => {
    expect(differences(rectangleOf(vector.geometry as never), vector.corners)).toEqual([])
  })
})

describe('racks: runs, bays, levels and codes', () => {
  it.each(racks.runs_of_segment)('a centre line from $start', (vector) => {
    const run = runOfSegment(vector.start as never, vector.end as never, vector.depth)
    expect(differences(run, vector.run)).toEqual([])
  })

  it.each(racks.runs_of_ring)('a footprint $about', (vector) => {
    expect(differences(runOfRing(vector.ring as unknown as Pt[]), vector.run)).toEqual([])
  })

  it.each(racks.bays)('$length m in bays of $width', (vector) => {
    expect(bayCount(vector.length, vector.width)).toBe(vector.bays)
  })

  it.each(racks.level_bottoms)('levels of $heights', (vector) => {
    const found = levelBottoms(vector.heights)
    expect(differences(found, { bottoms: vector.bottoms, height: vector.height })).toEqual([])
  })

  it.each(racks.codes)('codes: $about', (vector) => {
    const given = vector.settings as Record<string, unknown>
    const { positions, problems } = parsePositions(given.codes ?? [])
    const settings: CodeSettings = {
      pattern: given.pattern as string,
      aisle: (given.aisle as string) ?? '',
      aisleB: (given.aisle_b as string) ?? null,
      numbering: ((given.numbering as string) ?? 'forward') as Numbering,
      firstColumn: (given.first_column as number) ?? 1,
      columnStep: (given.column_step as number) ?? 1,
      firstLevel: (given.first_level as number) ?? 1,
      firstSlot: (given.first_slot as number) ?? 1,
      positions,
    }
    const shape = vector.structure
    const levels = Array.from({ length: shape.levels }, () => 0)
    const structure = { ...shape, levels, sides: shape.sides } as unknown as Parameters<
      typeof locationCodes
    >[0]
    const total = (vector as { total?: number }).total
    const start = (vector as { start?: number }).start ?? 0
    const found = locationCodes(structure, settings, vector.rack, start, total)
    expect({ codes: found.codes, problems: [...problems, ...found.problems] }).toEqual({
      codes: vector.codes,
      problems: vector.problems,
    })
  })

  it.each(arcs.cases)('arcs: $about', (vector) => {
    const points = arcPoints(vector.a as unknown as Pt, vector.b as unknown as Pt, vector.bulge)
    expect(differences(points, vector.points)).toEqual([])
  })

  it.each(labels.cases)('labels: $about', (vector) => {
    // To the millimetre, as the server: the same point, not one as far inside.
    expect(labelPoint(vector.rings as unknown as Pt[][])).toEqual(vector.at)
  })

  it.each(buildings.cases)('buildings: $about', (vector) => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: vector.features as unknown as SketchFeature[],
    })
    expect(buildingGroup(document, vector.building)).toEqual(vector.group)
    expect(Object.fromEntries(document.ids().map((id) => [id, buildingOf(document, id)]))).toEqual(
      vector.of,
    )
    const { dx, dy, degrees } = vector.move
    moveBuilding(document, vector.building, dx, dy, degrees)?.apply(document)
    const moved = vector.group.map((id) => {
      const item = document.get(id)!
      return { type: 'Feature', geometry: item.geometry, properties: item.properties }
    })
    expect(differences(moved, vector.moved)).toEqual([])
  })

  it.each(openings.cases)('openings: $about', (vector) => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: vector.features as unknown as SketchFeature[],
    })
    const after = Object.entries(vector.after).map(([id, geometry]) => ({
      ...document.get(id)!,
      geometry: geometry as never,
    }))
    const moved = followed(
      document,
      new Map(after.map((item) => [item.id, document.get(item.id)!])),
      new Map(after.map((item) => [item.id, item])),
      new Set(vector.skip),
    ).map((item) => ({ type: 'Feature', geometry: item.geometry, properties: item.properties }))
    expect(differences(moved, vector.moved)).toEqual([])
    expect(hostedBy(document, Object.keys(vector.after))).toEqual(vector.hosted)
  })

  it.each(doubleLines.cases)('double lines: $about', (vector) => {
    const found = doubleLineWalls(vector.elements as never)
    expect(differences(found.walls, vector.walls)).toEqual([])
    expect([found.used, found.unpaired]).toEqual([vector.used, vector.unpaired])
  })

  it.each(makeBuildings.cases)('make a building: $about', (vector) => {
    const document = SketchModel.from({
      type: 'FeatureCollection',
      features: vector.features.map((f) => ({
        type: 'Feature',
        ...f,
      })) as unknown as SketchFeature[],
    })
    const made = makeBuilding(document, vector.walls, vector.building, vector.number)
    const item = (id: string) => {
      const found = document.get(id)!
      return { id, geometry: found.geometry, properties: found.properties }
    }
    // The problem said, or the building and its walls once made.
    const outcome = (() => {
      if (!('command' in made)) return made
      made.command.apply(document)
      return { building: item(vector.building), walls: vector.walls.map(item) }
    })()
    expect(differences(outcome, vector.result)).toEqual([])
  })

  it.each(walls.cases)('walls: $about', (vector) => {
    const result = resolveWalls(
      vector.walls.map((w) => {
        const wall = w as { side?: LineSide; closed?: boolean; top?: number; tops?: number[] }
        return {
          key: w.id,
          points: w.points as unknown as Pt[],
          thickness: w.thickness,
          side: wall.side ?? 'axis',
          closed: wall.closed ?? false,
          top: wall.top ?? 3,
          tops: wall.tops ?? null,
        }
      }),
    )
    const runs = Object.fromEntries(
      [...result].map(([wall, found]) => [wall, found.map((run) => outline(run.ring))]),
    )
    expect(differences(runs, vector.runs)).toEqual([])
    // No ring goes out along a face and back: `outline` would hide it, the server's
    // polygons would not be valid.
    const spikes = [...result.values()].flat().flatMap((run) => turnsBack(run.ring))
    expect(spikes).toEqual([])
  })
})

/** The points where `ring` turns right back on itself. */
function turnsBack(ring: readonly Pt[]): Pt[] {
  return ring.filter((p, i) => {
    const before = ring[(i - 1 + ring.length) % ring.length]!
    const after = ring[(i + 1) % ring.length]!
    const u = [before[0] - p[0], before[1] - p[1]] as const
    const v = [after[0] - p[0], after[1] - p[1]] as const
    const off = u[0] * v[1] - u[1] * v[0]
    const longer = Math.max(u[0] * u[0] + u[1] * u[1], v[0] * v[0] + v[1] * v[1])
    return u[0] * v[0] + u[1] * v[1] > 0 && off * off <= 1e-8 * longer
  })
}

/** A ring as the vectors keep it (the server's `ring`): counter-clockwise, from its lowest
 * vertex, without the points on a straight edge. */
function outline(ring: readonly Pt[]): number[][] {
  const n = ring.length
  const kept = ring.filter((b, i) => {
    const a = ring[(i - 1 + n) % n]!
    const c = ring[(i + 1) % n]!
    return Math.abs((b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])) > 1e-12
  })
  let first = 0
  kept.forEach((p, i) => {
    const low = kept[first]!
    if (p[1] < low[1] || (p[1] === low[1] && p[0] < low[0])) first = i
  })
  return [...kept.slice(first), ...kept.slice(0, first)].map(([x, y]) => [x, y])
}

describe('stairs from their walking line', () => {
  it.each(stairs.cases)('stairs: $about', (vector) => {
    const found = stairsLayout(
      vector.points as unknown as Pt[],
      vector.width,
      vector.side as StairsSide,
      vector.rise,
      'riser_max' in vector ? (vector.riser_max as number) : RISER_MAX,
    )
    expect(differences(found, vector.stairs)).toEqual([])
  })
})

describe('ramps from their line', () => {
  it.each(ramps.cases)('ramps: $about', (vector) => {
    const found = rampLayout(
      vector.points as unknown as Pt[],
      vector.width,
      vector.side as StairsSide,
      vector.rise,
      'max_slope' in vector ? (vector.max_slope as number) : SLOPE_MAX,
    )
    expect(differences(found, vector.ramp)).toEqual([])
  })
})
