/**
 * Documents people write, checked in the browser against the published JSON
 * Schema (`contracts/documents.schema.json`) before the server checks what a
 * schema cannot (maps, floors, access). YAML is read and written with the
 * YAML 1.2 core schema, like the backend: `on`, `yes` and dates stay strings. Problems are
 * said in the person's language (locale area `documents`).
 */

import type { ErrorObject, ValidateFunction } from 'ajv'
import { CORE_SCHEMA, dump, load } from 'js-yaml'

import type { SketchDocument } from '@floormesh/contracts'
import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'
// Compiled from the schema when the contracts are generated: no code is made at run time.
import * as validators from '@/generated/validators'

// Written by the backend (`floormesh.editing`).
import shared from '../../../contracts/presets.json'

export type DocumentKind = 'ViewSpec' | 'SiteManifest' | 'SketchDocument' | 'WidgetSpec'

function validator(kind: DocumentKind): ValidateFunction {
  return validators[kind]
}

export interface Problem {
  /** Where, e.g. `filters.kinds.0`; empty for the whole document. */
  path: string
  message: string
}

/**
 * What Ajv says of a value, in the person's language, by its keyword (a type's by the type);
 * Ajv's English when the keyword is not known here.
 */
function ajvText(error: ErrorObject): string {
  const params = error.params as { limit?: unknown; pattern?: unknown; type?: unknown }
  const key =
    error.keyword === 'type'
      ? `documents.types.${String(params.type)}`
      : `documents.keywords.${error.keyword}`
  if (!i18n.global.te(key)) return error.message ?? error.keyword
  const limit = typeof params.limit === 'number' ? params.limit : 0
  const values = { limit: formatNumber(limit), pattern: String(params.pattern ?? '') }
  return i18n.global.t(key, values, limit)
}

function describe(error: ErrorObject): Problem {
  const path = error.instancePath.split('/').filter(Boolean).join('.')
  if (error.keyword === 'additionalProperties') {
    const extra = (error.params as { additionalProperty: string }).additionalProperty
    return {
      path: path ? `${path}.${extra}` : extra,
      message: i18n.global.t('documents.unknownField'),
    }
  }
  if (error.keyword === 'required') {
    const missing = (error.params as { missingProperty: string }).missingProperty
    return {
      path: path ? `${path}.${missing}` : missing,
      message: i18n.global.t('documents.required'),
    }
  }
  return { path, message: ajvText(error) }
}

/** Problems of a document against its schema; none when it is valid. */
export function validate(kind: DocumentKind, document: unknown): Problem[] {
  const check = validator(kind)
  if (check(document)) return []
  const seen = new Set<string>()
  return (check.errors ?? [])
    .filter((e) => e.keyword !== 'anyOf' && e.keyword !== 'if')
    .map(describe)
    .filter((p) => {
      const key = `${p.path}\u0000${p.message}`
      if (seen.has(key)) return false
      seen.add(key)
      return true
    })
}

export function parseYaml(text: string): { value: unknown; error: string | null } {
  try {
    return { value: load(text, { schema: CORE_SCHEMA }), error: null }
  } catch (error) {
    return { value: undefined, error: error instanceof Error ? error.message : String(error) }
  }
}

export function toYaml(value: unknown): string {
  return dump(value, { schema: CORE_SCHEMA, lineWidth: 100, noRefs: true })
}

/** Layer rules for a new map, as in the demo site: walls, racks, zones by layer name. */
/** What a new manifest's layers become (`floormesh.editing.sources`, which agents write
 * manifests with too). */
export const DEFAULT_LAYER_RULES = shared.layer_rules

/** A first site manifest for a map: one floor made of the uploaded files. */
export function starterManifest(options: {
  site: string
  title: string
  floor: string
  floorName?: string
  files: string[]
  units: 'm' | 'cm' | 'mm' | 'in' | 'ft'
}): string {
  return toYaml({
    site: options.site,
    title: options.title,
    floors: [
      {
        id: options.floor,
        ...(options.floorName ? { name: options.floorName } : {}),
        elevation: 0,
        sources: options.files.map((file) => ({ file, units: options.units })),
      },
    ],
    layer_rules: DEFAULT_LAYER_RULES,
  })
}

/** Rules for a map drawn in the editor: its layers, then those of drawings uploaded later. */
export const SKETCH_LAYER_RULES = [
  ...DEFAULT_LAYER_RULES.slice(0, -1),
  { match: '(?i)^fixtures$', generator: 'fixture' },
  // Cable trays: cables route in them (ADR-0021).
  { match: '(?i)^trays?$', generator: 'tray' },
  { match: '(?i)^markings$', generator: 'passthrough' },
  ...DEFAULT_LAYER_RULES.slice(-1),
]

export interface BlankFloor {
  id: string
  name?: string
  elevation: number
  /** Metres along x and y. */
  width: number
  depth: number
  /** Where its floor starts (its lower left corner), the origin unless it says. */
  x?: number
  y?: number
}

/** A manifest for a map drawn from scratch: its floors, no drawings yet. */
export function blankManifest(options: { site: string; title: string; floors: BlankFloor[] }) {
  return {
    site: options.site,
    title: options.title,
    floors: options.floors.map((f) => ({
      id: f.id,
      ...(f.name ? { name: f.name } : {}),
      elevation: f.elevation,
      sources: [],
    })),
    layer_rules: SKETCH_LAYER_RULES,
  }
}

/** A floor's first sketch: its floor, a rectangle from the origin. */
export function floorSketch(floor: BlankFloor): SketchDocument {
  const [x, y] = [floor.x ?? 0, floor.y ?? 0]
  const [w, d] = [x + floor.width, y + floor.depth]
  return {
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'Polygon',
          coordinates: [
            [
              [x, y],
              [w, y],
              [w, d],
              [x, d],
              [x, y],
            ],
          ],
        },
        properties: { layer: 'floor', generator: 'floor', id: `${floor.id.toLowerCase()}-floor` },
      },
    ],
  }
}
