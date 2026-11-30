/**
 * What the map editor draws: layer presets for new shapes, and the properties
 * each built-in generator reads from a shape (spec §8, `docs/maps.md`).
 */

import type { WallType } from '@floormesh/contracts'
import type { DrawKind } from '@floormesh/engine/editor'
import { heightsOf, layoutOf } from '@floormesh/engine/racks'
import { i18n } from '@/i18n'
// Written by the backend (`floormesh.editing.presets`), which agents draw with too.
import shared from '../../../contracts/presets.json'
import { PLACE_LEVELS } from './places'

/** The drag-and-drop type of widgets dragged from the palette onto the map editor. */
export const WIDGET_DRAG_TYPE = 'application/x-floormesh-widget'

export const ZONE_TYPES: readonly string[] = shared.zone_types

/** The built-in kinds of walls (ADR-0062); a map adds its own in its manifest. */
export const WALL_TYPES = shared.wall_types as WallType[]

/** What amenity zones are for (ADR-0028). */
export const AMENITIES = ['toilet', 'coffee', 'break_area', 'exit', 'muster_point'] as const

/** What a building's rooms are for (ADR-0062): suggestions, any word will do. */
export const ROOM_USES = [
  'office',
  'storage',
  'production',
  'corridor',
  'meeting',
  'canteen',
  'toilet',
  'technical',
] as const

/** What a building's areas outside its walls are for (ADR-0062): the uses floors are
 * coloured after, a `lawn` with grass on it; any word will do. */
export const FLOOR_USES: readonly string[] = shared.floor_uses.map((use) => use.id)

/** A building's room: a zone of type `room`. */
const room = (p: Record<string, unknown>) => p.type === 'room'

export interface DrawPreset {
  id: string
  label: string
  layer: string
  generator: string
  /** The shapes this preset accepts. */
  kinds: DrawKind[]
  /** Properties of new shapes. */
  properties?: Record<string, unknown>
}

export const PRESETS = shared.presets as DrawPreset[]

/** The properties of a shape drawn as `preset`. */
export function newShape(preset: DrawPreset): Record<string, unknown> {
  return { layer: preset.layer, generator: preset.generator, ...preset.properties }
}

/** A shape drawn as another preset: what the former generator read goes, its id and name
 * stay (as `floormesh.editing.presets.drawn_as`). */
export function drawnAs(
  properties: Record<string, unknown>,
  preset: DrawPreset,
): Record<string, unknown> {
  const kept = Object.fromEntries(
    (['id', 'name'] as const).filter((key) => properties[key]).map((key) => [key, properties[key]]),
  )
  return { ...kept, ...newShape(preset) }
}

/** The preset to switch to when a tool draws shapes the current one does not accept. */
export function presetFor(kind: DrawKind, current: DrawPreset): DrawPreset {
  if (current.kinds.includes(kind)) return current
  return PRESETS.find((p) => p.kinds.includes(kind))!
}

/**
 * A property a generator reads from a shape. Its texts (its name, a select's options, the
 * default it says in words) are the interface's, under `fields.<generator>.<key>`: read them
 * with `fieldLabel`, `optionLabel` and `fieldFallback`.
 */
export interface PropertyField {
  key: string
  /** `zone`: the id of another zone of the floor; `walltype`: one of the map's kinds of
   * walls; `building`: the id of one of the floor's buildings. */
  type: 'number' | 'text' | 'select' | 'widget' | 'sources' | 'zone' | 'walltype' | 'building'
  unit?: string
  min?: number
  max?: number
  step?: number
  integer?: boolean
  options?: readonly string[]
  /** Values offered for a free text. */
  suggestions?: readonly string[]
  /** The value the generator uses when the shape does not say (shown as a placeholder); a
   * default said in words is in the interface's texts (`fields.<generator>.<key>.fallback`). */
  fallback?: string
  /** Shown only for shapes it says yes to (a rack's codes, once it has bays). */
  when?: (properties: Record<string, unknown>) => boolean
}

/** A structured rack's (ADR-0040), and one with a code pattern. */
const structured = (p: Record<string, unknown>) => layoutOf(p) !== null
const coded = (p: Record<string, unknown>) =>
  structured(p) && typeof p.code_pattern === 'string' && p.code_pattern !== ''
const integer = (key: string, min?: number): PropertyField => ({
  key,
  type: 'number',
  step: 1,
  integer: true,
  fallback: '1',
  when: coded,
  ...(min === undefined ? {} : { min }),
})

/** Per-shape parameters of the built-in generators. */
export const FIELDS: Record<string, PropertyField[]> = {
  zone: [
    { key: 'type', type: 'select', options: [...ZONE_TYPES, 'room'] },
    // A building's rooms (ADR-0062).
    { key: 'use', type: 'text', suggestions: ROOM_USES, when: room },
    { key: 'number', type: 'text', when: room },
    // Its false ceiling, lower than the building's (iteration 19).
    { key: 'ceiling', type: 'number', unit: 'm', min: 0, step: 0.1, when: room },
    { key: 'exit_margin', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: '0' },
    { key: 'min_dwell', type: 'number', unit: 's', min: 0, step: 1, fallback: '0' },
    // Places (ADR-0025): a zone with a level nests into the place around it.
    { key: 'level', type: 'text', suggestions: PLACE_LEVELS },
    { key: 'parent', type: 'zone' },
    { key: 'amenity', type: 'text', suggestions: AMENITIES },
    // Privacy zones (ADR-0028): people in them are neither shown nor recorded.
    { key: 'people', type: 'select', options: ['shown', 'hidden'] },
  ],
  wall: [
    // Its kind (ADR-0062): what it says it need not.
    { key: 'type', type: 'walltype' },
    { key: 'height', type: 'number', unit: 'm', min: 0.1, step: 0.1, fallback: '3' },
    { key: 'thickness', type: 'number', unit: 'm', min: 0.01, step: 0.05, fallback: '0.2' },
    // Its base above the floor: on a mezzanine.
    { key: 'base_z', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: '0' },
    // A face on the line, kept there whatever the thickness (ADR-0062).
    { key: 'side', type: 'select', options: ['', 'left', 'right', 'inside', 'outside'] },
    { key: 'to_storey', type: 'select', options: ['', 'true'] },
    // Exposed bricks, for a type with them (ADR-0062): on which faces.
    { key: 'finish_on', type: 'select', options: ['', 'left', 'right'] },
    // Cut down when a view looks into a building (iteration 19): as its type says, or not.
    { key: 'keep_whole', type: 'select', options: ['', 'true', 'false'] },
    { key: 'always_low', type: 'select', options: ['', 'true', 'false'] },
    // Walls that meet (ADR-0062): a building's do; others when they say so.
    { key: 'join', type: 'select', options: ['', 'true'] },
  ],
  // A building (ADR-0062): the floor its walls close, its name and number.
  building: [{ key: 'number', type: 'text' }],
  // A floor; a building's area outside its walls, coloured after its use (ADR-0062).
  floor: [
    { key: 'use', type: 'text', suggestions: FLOOR_USES },
    { key: 'building', type: 'building' },
    { key: 'color', type: 'text' },
  ],
  rack: [
    { key: 'levels', type: 'number', min: 1, step: 1, integer: true, fallback: '1' },
    { key: 'level_height', type: 'number', unit: 'm', min: 0.1, step: 0.1, fallback: '1.5' },
    // Its depth, when drawn as a line.
    { key: 'depth', type: 'number', unit: 'm', min: 0.1, step: 0.1, fallback: '1.1' },
    { key: 'base_z', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: '0' },
    // A structured rack (ADR-0040): any of these cuts it into bays.
    { key: 'type', type: 'select', options: ['', 'pallet', 'shelving'] },
    // As its kind of bays says when it does not.
    { key: 'bay_width', type: 'number', unit: 'm', min: 0.3, step: 0.1 },
    {
      key: 'slots_per_bay',
      type: 'number',
      min: 1,
      max: 20,
      step: 1,
      integer: true,
      fallback: '1',
    },
    { key: 'level_heights', type: 'text', unit: 'm' },
    { key: 'double_sided', type: 'select', options: ['', 'true'] },
    // Location codes of a rack with bays (ADR-0040); its default shows the first suggestion.
    {
      key: 'code_pattern',
      type: 'text',
      suggestions: ['{aisle:02}-{column:02}-{level}{slot?}', '{rack}-{column:02}-{level:A}{slot?}'],
      when: structured,
    },
    { key: 'aisle', type: 'text', when: coded },
    { key: 'aisle_b', type: 'text', when: (p) => coded(p) && layoutOf(p)?.sides === 2 },
    { key: 'numbering', type: 'select', options: ['', 'reverse', 'serpentine'], when: coded },
    integer('first_column'),
    // 2: odd or even columns.
    integer('column_step', 1),
    integer('first_level'),
    integer('first_slot'),
  ],
  location: [
    { key: 'code', type: 'text' },
    // The size of a location drawn as a point.
    { key: 'size', type: 'number', unit: 'm', min: 0.1, step: 0.1, fallback: '1' },
    { key: 'height', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: '0' },
    { key: 'base_z', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: '0' },
  ],
  tray: [
    { key: 'width', type: 'number', unit: 'm', min: 0.05, step: 0.05, fallback: '0.3' },
    // Its depth.
    { key: 'height', type: 'number', unit: 'm', min: 0.02, step: 0.01, fallback: '0.1' },
    { key: 'base_z', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: '3' },
  ],
  door: openingFields('0.9', '2.1', '0'),
  gate: openingFields('4', '1.8', '0'),
  'sectional-door': openingFields('4', '4', '0'),
  window: openingFields('1.2', '1.2', '1'),
  fixture: [
    { key: 'widget', type: 'widget' },
    { key: 'rotation', type: 'number', unit: '°', step: 15, fallback: '0' },
    { key: 'scale', type: 'number', min: 0.1, max: 100, step: 0.1, fallback: '1' },
    { key: 'z', type: 'number', unit: 'm', step: 0.1, fallback: '0' },
  ],
}

/** The fields of a door, gate, sectional door or window, with its generator's defaults. */
function openingFields(width: string, height: string, sill: string): PropertyField[] {
  return [
    // Its width, when drawn as a point; its rotation, then.
    { key: 'width', type: 'number', unit: 'm', min: 0.1, step: 0.1, fallback: width },
    { key: 'rotation', type: 'number', unit: '°', step: 15, fallback: '0' },
    { key: 'height', type: 'number', unit: 'm', min: 0.1, step: 0.1, fallback: height },
    { key: 'sill', type: 'number', unit: 'm', min: 0, step: 0.1, fallback: sill },
    { key: 'leaves', type: 'select', options: ['1', '2'] },
    // The hinges of a single leaf.
    { key: 'hinge', type: 'select', options: ['left', 'right'] },
    {
      key: 'motion',
      type: 'select',
      options: ['swing', 'slide', 'roll', 'tilt', 'fold', 'pocket'],
    },
    // Folding doors' and sectional doors' panels, windows' panes (ADR-0062): 4 for a
    // folding leaf, 5 for a sectional door, 1 otherwise when the shape does not say.
    {
      key: 'panels',
      type: 'number',
      min: 1,
      max: 30,
      step: 1,
      integer: true,
      when: (p) => p.motion === 'fold' || p.generator === 'sectional-door',
    },
    {
      key: 'columns',
      type: 'number',
      min: 1,
      max: 20,
      step: 1,
      integer: true,
      fallback: '1',
      when: (p) => p.generator === 'window',
    },
    {
      key: 'rows',
      type: 'number',
      min: 1,
      max: 20,
      step: 1,
      integer: true,
      fallback: '1',
      when: (p) => p.generator === 'window',
    },
    // The time a command has to be carried out in.
    { key: 'timeout', type: 'number', unit: 's', min: 1, step: 5, fallback: '30' },
    { key: 'sources', type: 'sources' },
  ]
}

// --- the fields' texts in the interface's language (ADR-0074) ------------------------------

/** The generators whose fields are an opening's. */
const OPENINGS = new Set(['door', 'gate', 'sectional-door', 'window'])

/** Where a field's texts are: `fields.<generator>.<key>`, a door's or a window's under
 * `opening`, the name of any shape under `fields.name`. */
function fieldPath(generator: string | null, field: PropertyField): string {
  if (field.key === 'name') return 'fields.name'
  return `fields.${OPENINGS.has(generator ?? '') ? 'opening' : generator}.${field.key}`
}

/** A field's name in the interface's language; its key when the texts have none. */
export function fieldLabel(generator: string | null, field: PropertyField): string {
  const { t, te } = i18n.global
  const key = `${fieldPath(generator, field)}.label`
  return te(key) ? t(key) : field.key
}

/** What the generator uses when the shape does not say, in the interface's language: in
 * words when the texts say it (a code pattern's example is the field's first suggestion),
 * else the field's value; nothing when it has neither. */
export function fieldFallback(generator: string | null, field: PropertyField): string {
  const { t, te } = i18n.global
  const key = `${fieldPath(generator, field)}.fallback`
  return te(key) ? t(key, { pattern: field.suggestions?.[0] ?? '' }) : (field.fallback ?? '')
}

/** What a select shows for one of its options, in the interface's language; the option
 * itself when the texts have nothing for it (a door's number of leaves). */
export function optionLabel(
  generator: string | null,
  field: PropertyField,
  option: string,
): string {
  const { t, te } = i18n.global
  const key = `${fieldPath(generator, field)}.options.${option === '' ? '_' : option}`
  return te(key) ? t(key) : option
}

/** A built-in kind of wall's name in the interface's language; a map's own kinds keep theirs. */
export function wallTypeName(type: Pick<WallType, 'id' | 'name'>): string {
  const { t, te } = i18n.global
  const builtIn = WALL_TYPES.some((w) => w.id === type.id && w.name === type.name)
  return builtIn && te(`wallTypes.${type.id}`) ? t(`wallTypes.${type.id}`) : type.name
}

/** The layers new shapes are drawn on: those of the presets. */
const PRESET_LAYERS = new Set(PRESETS.map((preset) => preset.layer))

/** A layer of the sketch by its name in the interface's language, for the layers new shapes
 * are drawn on (`sketchLayers.<layer>`); `null` for any other (a drawing's, a map's own),
 * which is shown by its id. */
export function layerName(layer: string): string | null {
  const { t, te } = i18n.global
  const key = `sketchLayers.${layer}`
  return PRESET_LAYERS.has(layer) && te(key) ? t(key) : null
}

/** The roles of the devices a door's live state comes from. */
export const SOURCE_ROLES = ['contact', 'actuator', 'command'] as const
export type SourceRole = (typeof SOURCE_ROLES)[number]

/**
 * A door's devices by role, from its `sources` (text `role:id, ...` or `[{entity, role}]`);
 * a station's (ADR-0025), with the roles its widget names.
 */
export function parseSources(
  value: unknown,
  roles: readonly string[] = SOURCE_ROLES,
): Partial<Record<string, string>> {
  const found: Partial<Record<string, string>> = {}
  const items: unknown[] =
    typeof value === 'string'
      ? value.split(',').map((part) => {
          const [role, entity] = part.split(':').map((s) => s.trim())
          return { role, entity }
        })
      : Array.isArray(value)
        ? value
        : []
  for (const item of items) {
    const { role, entity } = (item ?? {}) as { role?: string; entity?: string }
    if (entity && role && roles.includes(role)) found[role] = entity
  }
  return found
}

/** Devices as the text `sources` keeps (nothing when there are none). */
export function formatSources(
  sources: Partial<Record<string, string>>,
  roles: readonly string[] = SOURCE_ROLES,
): string | undefined {
  const parts = roles.filter((r) => sources[r]?.trim()).map((r) => `${r}:${sources[r]!.trim()}`)
  return parts.length ? parts.join(', ') : undefined
}

/** A field's value typed in a form: a number (or nothing when empty), or the text. */
export function parseField(field: PropertyField, raw: string): unknown {
  if (field.key === 'leaves') return raw === '' ? undefined : Number(raw)
  // Levels are labels in lower case, like kinds: "Work centre" is `work_centre`.
  if (field.key === 'level' || field.key === 'amenity') {
    const level = raw.trim().toLowerCase().replace(/\s+/g, '_')
    return level === '' ? undefined : level
  }
  if (field.type === 'zone' || field.type === 'walltype' || field.type === 'building')
    return raw.trim() === '' ? undefined : raw.trim()
  if (field.key === 'double_sided' || field.key === 'to_storey' || field.key === 'join')
    return raw === 'true' ? true : undefined
  // Yes or no, said by a wall over its type's (iteration 19).
  if (field.key === 'keep_whole' || field.key === 'always_low')
    return raw === 'true' ? true : raw === 'false' ? false : undefined
  // A rack's level heights (ADR-0040): a list, kept as typed until it is one.
  if (field.key === 'level_heights') return raw.trim() === '' ? undefined : (heightsOf(raw) ?? raw)
  if (field.type !== 'number') return raw === '' ? undefined : raw
  if (raw.trim() === '') return undefined
  const value = Number(raw)
  if (!Number.isFinite(value)) return undefined
  return field.integer ? Math.round(value) : value
}
