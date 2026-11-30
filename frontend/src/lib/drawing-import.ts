/**
 * The import assistant's choices (ADR-0057), as the DXF or DWG source of a site manifest
 * writes them: what to keep of a drawing, where it stands, how far to lighten it. And the
 * way back, from a source the assistant wrote to its choices.
 */

import type { DrawingAnalysis, DrawingBox, DrawingEstimate, LayerFacts } from '@floormesh/contracts'

import { DEFAULT_LAYER_RULES } from './documents'

export type LengthUnit = 'm' | 'cm' | 'mm' | 'in' | 'ft'
export type BlockAction = 'explode' | 'footprint' | 'point' | 'drop'

export const UNIT_METERS: Record<LengthUnit, number> = {
  m: 1,
  cm: 0.01,
  mm: 0.001,
  in: 0.0254,
  ft: 0.3048,
}

/** A drawing's source in the site manifest (`SourceSpec`). */
export interface DrawingSource {
  file: string
  units?: LengthUnit
  offset?: [number, number]
  rotation?: number
  skip_hidden?: boolean
  layers?: { include?: string[]; exclude?: string[] }
  blocks?: { match: string; action: BlockAction }[]
  crop?: [number, number][]
  merge?: boolean
  simplify?: number
  min_size?: number
  [other: string]: unknown
}

export interface ImportChoices {
  file: string
  units: LengthUnit
  offset: [number, number]
  /** Degrees, counter-clockwise. */
  rotation: number
  skipHidden: boolean
  /** Layers left out by name; with `skipHidden`, those CAD hides go anyway. */
  leftOut: string[]
  /** What becomes of each block, by the name rules match; `explode` when missing. */
  blocks: Record<string, BlockAction>
  /** In the drawing's units; `null`: all of it. */
  crop: DrawingBox | null
  merge: boolean
  /** Millimetres; 0: none. */
  simplifyMm: number
  /** Centimetres; 0: none. */
  minSizeCm: number
  /** Where north is on the drawing, degrees counter-clockwise from its up; `null`: unknown
   * (ADR-0059). The site's north adds the drawing's `rotation`. */
  north: number | null
}

/** What the assistant proposes for a drawing never imported: what CAD shows, lightened as
 * a plant's drawing usually needs to be traced (a few millimetres, a few centimetres). */
export function defaultChoices(analysis: DrawingAnalysis): ImportChoices {
  return {
    file: analysis.file,
    units: analysis.units ?? 'mm',
    offset: [0, 0],
    rotation: 0,
    skipHidden: true,
    leftOut: [],
    blocks: {},
    crop: null,
    merge: true,
    simplifyMm: 5,
    minSizeCm: 3,
    north: null,
  }
}

/** North as two points of a drawing's north arrow give it, its tail then its head: degrees
 * counter-clockwise from the drawing's up. */
export function northFromPoints(tail: [number, number], head: [number, number]): number {
  const degrees = (Math.atan2(-(head[0] - tail[0]), head[1] - tail[1]) * 180) / Math.PI
  return Math.round(degrees * 100) / 100 || 0 // not -0
}

/** The site's north the choices give: on the drawing, turned as the drawing is on the site;
 * in `(-180, 180]`. */
export function siteNorth(choices: ImportChoices): number | null {
  if (choices.north === null) return null
  const turned = (((choices.north + choices.rotation) % 360) + 360) % 360
  return Math.round((turned > 180 ? turned - 360 : turned) * 100) / 100
}

/** A pattern matching `name` alone, case ignored as CAD does (RE2 syntax). */
export function exactly(name: string): string {
  return `(?i)^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`
}

/** The name an `exactly` pattern matches, or `null` for any other pattern. */
export function exactName(pattern: string): string | null {
  const found = /^\(\?i\)\^(.*)\$$/.exec(pattern)
  if (!found) return null
  const body = found[1]!
  // Unescaped, it must hold no operator left: then it names one layer or block.
  if (/(?<!\\)[.*+?^${}()|[\]]/.test(body)) return null
  return body.replace(/\\(.)/g, '$1')
}

/** The layers kept by choice: shown ones (or every one, without `skipHidden`) not left out. */
export function keptLayers(layers: LayerFacts[], choices: ImportChoices): LayerFacts[] {
  const out = new Set(choices.leftOut.map((n) => n.toLowerCase()))
  return layers.filter(
    (l) => !(choices.skipHidden && l.state !== 'shown') && !out.has(l.name.toLowerCase()),
  )
}

/** The source the choices make; only what differs from a plain import is written. */
export function sourceFrom(choices: ImportChoices, analysis: DrawingAnalysis): DrawingSource {
  const source: DrawingSource = { file: choices.file, units: choices.units }
  if (choices.offset[0] || choices.offset[1]) source.offset = choices.offset
  if (choices.rotation) source.rotation = choices.rotation
  if (choices.skipHidden) source.skip_hidden = true
  if (choices.leftOut.length) {
    const kept = keptLayers(analysis.layers, choices).map((l) => l.name)
    source.layers =
      kept.length < choices.leftOut.length
        ? { include: kept.map(exactly) }
        : { exclude: [...choices.leftOut].sort().map(exactly) }
  }
  const rules = Object.entries(choices.blocks)
    .filter(([, action]) => action !== 'explode')
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([name, action]) => ({ match: exactly(name), action }))
  if (rules.length) source.blocks = rules
  if (choices.crop && !covers(choices.crop, analysis.extents)) {
    source.crop = [
      [round(choices.crop.min[0]), round(choices.crop.min[1])],
      [round(choices.crop.max[0]), round(choices.crop.max[1])],
    ]
  }
  if (choices.merge) source.merge = true
  if (choices.simplifyMm > 0) source.simplify = choices.simplifyMm / 1000
  if (choices.minSizeCm > 0) source.min_size = choices.minSizeCm / 100
  return source
}

/** The choices a source written by the assistant stands for, and what in it the assistant
 * cannot show (hand-written patterns): writing again would replace those. */
export function choicesFrom(
  source: DrawingSource,
  analysis: DrawingAnalysis,
  north: number | null = null,
): { choices: ImportChoices; unknown: string[] } {
  const unknown: string[] = []
  const names = (patterns: string[] | undefined, field: string) =>
    (patterns ?? []).flatMap((p) => {
      const name = exactName(p)
      if (name === null) unknown.push(`${field}: ${p}`)
      return name === null ? [] : [name]
    })
  const choices: ImportChoices = {
    ...defaultChoices(analysis),
    file: source.file,
    units: source.units ?? analysis.units ?? 'm',
    offset: source.offset ?? [0, 0],
    rotation: source.rotation ?? 0,
    skipHidden: source.skip_hidden ?? false,
    merge: source.merge ?? false,
    simplifyMm: source.simplify ? round(source.simplify * 1000) : 0,
    minSizeCm: source.min_size ? round(source.min_size * 100) : 0,
    crop: source.crop?.length === 2 ? box(source.crop[0]!, source.crop[1]!) : null,
    north: null,
  }
  if (north !== null) {
    choices.north = siteNorth({ ...choices, north, rotation: -(source.rotation ?? 0) })
  }
  if (source.crop && source.crop.length !== 2) unknown.push('crop: a polygon')
  const excluded = names(source.layers?.exclude, 'layers.exclude')
  const included = new Set(names(source.layers?.include, 'layers.include').map(lower))
  choices.leftOut = (
    source.layers?.include
      ? analysis.layers.map((l) => l.name).filter((n) => !included.has(n.toLowerCase()))
      : excluded
  ).sort((a, b) => a.localeCompare(b))
  for (const rule of source.blocks ?? []) {
    const name = exactName(rule.match)
    if (name === null) unknown.push(`blocks: ${rule.match}`)
    else choices.blocks[name] = rule.action
  }
  return { choices, unknown }
}

/** The manifest with `source` on its floor, replacing the source of the same file there
 * (keeping what the assistant does not manage, such as `blocks_as_points`). A new
 * manifest starts with the default layer rules, which draw any other layer as it is. */
export function withSource(
  manifest: Record<string, unknown> | null,
  site: { id: string; title: string },
  floor: { id: string; name?: string },
  source: DrawingSource,
  drawEveryLayer: boolean,
  north: number | null = null,
): Record<string, unknown> {
  if (!manifest) {
    return {
      site: site.id,
      title: site.title,
      ...(north !== null ? { north } : {}),
      floors: [
        {
          id: floor.id,
          ...(floor.name ? { name: floor.name } : {}),
          elevation: 0,
          sources: [source],
        },
      ],
      layer_rules: DEFAULT_LAYER_RULES,
    }
  }
  const floors = Array.isArray(manifest.floors)
    ? [...(manifest.floors as Record<string, unknown>[])]
    : []
  const at = floors.findIndex((f) => f.id === floor.id)
  const existing =
    at >= 0
      ? floors[at]!
      : { id: floor.id, ...(floor.name ? { name: floor.name } : {}), elevation: 0 }
  const sources = Array.isArray(existing.sources) ? [...(existing.sources as DrawingSource[])] : []
  const same = sources.findIndex((s) => s.file === source.file)
  const kept = same >= 0 ? unmanaged(sources[same]!) : {}
  if (same >= 0) sources[same] = { ...kept, ...source }
  else sources.push(source)
  const next = { ...existing, sources }
  if (at >= 0) floors[at] = next
  else floors.push(next)
  const rules = Array.isArray(manifest.layer_rules)
    ? [...(manifest.layer_rules as Record<string, unknown>[])]
    : []
  if (drawEveryLayer && !rules.some((r) => r.match === '.*')) {
    rules.push({ match: '.*', generator: 'passthrough' })
  }
  return { ...manifest, ...(north !== null ? { north } : {}), floors, layer_rules: rules }
}

/** Whether a manifest already draws layers no rule names (a catch-all rule). */
export function drawsEveryLayer(manifest: Record<string, unknown> | null): boolean {
  if (!manifest) return true // a new manifest starts with one
  const rules = Array.isArray(manifest.layer_rules)
    ? (manifest.layer_rules as { match: string }[])
    : []
  return rules.some((r) => r.match === '.*')
}

/** The source of `file` on `floor` in a manifest, if there is one. */
export function sourceOf(
  manifest: Record<string, unknown> | null,
  floor: string,
  file: string,
): DrawingSource | null {
  const floors = Array.isArray(manifest?.floors)
    ? (manifest.floors as Record<string, unknown>[])
    : []
  const found = floors.find((f) => f.id === floor)
  const sources = Array.isArray(found?.sources) ? (found.sources as DrawingSource[]) : []
  return sources.find((s) => s.file === file) ?? null
}

/** What the editor draws fluidly today, one object per primitive: about the lightened
 * drawing of a plant of four halls (17,000 primitives, 5.7 MB). */
export const BUDGET = { primitives: 25_000, sceneBytes: 8 * 1024 * 1024 }

/** How an estimate weighs against the budget: within it, up to twice it, or beyond. */
export function weight(estimate: DrawingEstimate): 'light' | 'heavy' | 'too-heavy' {
  const share = Math.max(
    estimate.primitives / BUDGET.primitives,
    estimate.scene_bytes / BUDGET.sceneBytes,
  )
  return share <= 1 ? 'light' : share <= 2 ? 'heavy' : 'too-heavy'
}

/** An AutoCAD colour index as a CSS colour; 7, white or black in CAD, follows the text. */
export function aciColor(index: number): string {
  const named = ['', '#ff0000', '#ffff00', '#00ff00', '#00ffff', '#0000ff', '#ff00ff']
  if (index >= 1 && index <= 6) return named[index]!
  if (index === 8) return '#808080'
  if (index === 9) return '#c0c0c0'
  if (index >= 250 && index <= 255) {
    const grey = [51, 91, 132, 173, 214, 255][index - 250]!
    return `rgb(${grey}, ${grey}, ${grey})`
  }
  if (index >= 10 && index <= 249) {
    const hue = Math.floor((index - 10) / 10) * 15
    const step = (index - 10) % 10
    const value = [1, 1, 0.8, 0.8, 0.6, 0.6, 0.5, 0.5, 0.3, 0.3][step]!
    const saturation = step % 2 === 0 ? 1 : 0.5
    return hsv(hue, saturation, value)
  }
  return 'currentColor'
}

function hsv(hue: number, saturation: number, value: number): string {
  const f = (n: number) => {
    const k = (n + hue / 60) % 6
    return Math.round(255 * (value - value * saturation * Math.max(0, Math.min(k, 4 - k, 1))))
  }
  return `rgb(${f(5)}, ${f(3)}, ${f(1)})`
}

function covers(crop: DrawingBox, extents: DrawingBox | null): boolean {
  return (
    !!extents &&
    crop.min[0] <= extents.min[0] &&
    crop.min[1] <= extents.min[1] &&
    crop.max[0] >= extents.max[0] &&
    crop.max[1] >= extents.max[1]
  )
}

function box(a: [number, number], b: [number, number]): DrawingBox {
  return {
    min: [Math.min(a[0], b[0]), Math.min(a[1], b[1])],
    max: [Math.max(a[0], b[0]), Math.max(a[1], b[1])],
  }
}

function unmanaged(source: DrawingSource): Record<string, unknown> {
  const managed = new Set([
    'file',
    'units',
    'offset',
    'rotation',
    'skip_hidden',
    'layers',
    'blocks',
    'crop',
    'merge',
    'simplify',
    'min_size',
  ])
  return Object.fromEntries(Object.entries(source).filter(([key]) => !managed.has(key)))
}

const lower = (s: string) => s.toLowerCase()
const round = (n: number) => Math.round(n * 1000) / 1000
