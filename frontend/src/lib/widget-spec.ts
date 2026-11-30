/**
 * Widget definitions as the studio edits them: the draft's `spec` (what was
 * written, `widget.yaml` as JSON), with the fields the forms need filled in,
 * and back to a tidy document. Fields the forms do not know are kept as they
 * are, so the YAML can say more than the forms.
 */

export type AttributeType =
  'number' | 'string' | 'boolean' | 'object' | 'array' | 'person' | 'location'
export const ATTRIBUTE_TYPES: AttributeType[] = [
  'number',
  'string',
  'boolean',
  'object',
  'array',
  'person',
  'location',
]

export interface PartStyle {
  color?: string | null
  effect?: 'none' | 'blink' | 'pulse' | null
}

export interface Variant {
  view2d?: Record<string, unknown> & {
    icon?: string | null
    size?: [number, number] | null
    rotate?: boolean | null
    trail?: string | null
    opacity?: number | null
    badge?: string | null
  }
  view3d?: Record<string, unknown> | null
  templates?: Record<string, string> | null
  parts?: Record<string, PartStyle> | null
  [key: string]: unknown
}

export interface StateRule extends Variant {
  id: string
  priority?: number
  when: string
}

export interface EventRule extends Variant {
  id?: string | null
  on: string
  when?: string | null
  duration?: string
  until?: string | null
  auto_open?: 'popup' | 'tooltip' | null
}

export interface Interaction {
  draggable: boolean
  rotatable: boolean
  snap: number
  within: string[]
  floors: string[]
  create: boolean
}

export interface EditableSpec {
  id: string
  type?: 'entity' | 'link'
  name?: string | null
  version?: string
  match: { kind?: string | null; tags_any: string[]; where?: string | null }
  attributes_schema: Record<string, AttributeType>
  parts: string[]
  base: Variant & { view2d: NonNullable<Variant['view2d']> }
  states: StateRule[]
  events: EventRule[]
  interaction?: Interaction | null
  [key: string]: unknown
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T

/** The draft's definition with every field the forms edit present. */
export function editable(raw: Record<string, unknown>): EditableSpec {
  const spec = clone(raw) as Partial<EditableSpec> & Record<string, unknown>
  const match = (spec.match ?? {}) as EditableSpec['match']
  const base = (spec.base ?? {}) as EditableSpec['base']
  return {
    ...spec,
    id: String(spec.id ?? ''),
    match: { ...match, tags_any: [...(match.tags_any ?? [])] },
    attributes_schema: { ...spec.attributes_schema },
    parts: [...(spec.parts ?? [])],
    base: { ...base, view2d: { ...base.view2d } },
    states: [...(spec.states ?? [])],
    events: [...(spec.events ?? [])],
  }
}

const empty = (value: unknown): boolean =>
  value === null ||
  value === undefined ||
  value === '' ||
  (Array.isArray(value) && value.length === 0) ||
  (typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length === 0)

/** Drop keys with nothing in them, recursively (the server fills in the defaults). */
function tidy(value: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [key, item] of Object.entries(value)) {
    const cleaned =
      item && typeof item === 'object' && !Array.isArray(item)
        ? tidy(item as Record<string, unknown>)
        : item
    if (!empty(cleaned)) out[key] = cleaned
  }
  return out
}

/** Whether the widget draws links (a line) rather than entities (ADR-0021). */
export const isLinkWidget = (spec: { type?: string | null }): boolean => spec.type === 'link'

/**
 * What is saved: the definition without empty fields; `base.view2d` always
 * stays, except for link widgets, which have none.
 */
export function document(spec: EditableSpec): Record<string, unknown> {
  const out = tidy(clone(spec) as unknown as Record<string, unknown>)
  const base = (out.base ?? {}) as Record<string, unknown>
  out.base = isLinkWidget(spec) ? base : { ...base, view2d: base.view2d ?? {} }
  if (spec.interaction) out.interaction = clone(spec.interaction)
  return out
}

function variants(spec: EditableSpec): Variant[] {
  return [spec.base, ...spec.states, ...spec.events]
}

/** Rename a part everywhere it is styled. The icon's `data-part` is the caller's business. */
export function renamePart(spec: EditableSpec, from: string, to: string): EditableSpec {
  const next = clone(spec)
  next.parts = next.parts.map((p) => (p === from ? to : p))
  for (const variant of variants(next)) {
    if (variant.parts && from in variant.parts) {
      variant.parts = Object.fromEntries(
        Object.entries(variant.parts).map(([p, style]) => [p === from ? to : p, style]),
      )
    }
  }
  return next
}

/** Remove a part, and its styles in the base, the states and the events. */
export function removePart(spec: EditableSpec, part: string): EditableSpec {
  const next = clone(spec)
  next.parts = next.parts.filter((p) => p !== part)
  for (const variant of variants(next)) {
    if (variant.parts && part in variant.parts) {
      const { [part]: _removed, ...rest } = variant.parts
      variant.parts = rest
    }
  }
  return next
}

/** A part name the server accepts: lower case, starting with a letter. */
export function validPart(name: string): boolean {
  return /^[a-z][a-z0-9_-]{0,31}$/.test(name)
}

/** Event rule ids as the server names them: `id`, or `<on>#<index>`. */
export function eventIds(spec: Pick<EditableSpec, 'events'>): string[] {
  return spec.events.map((rule, index) => rule.id || `${rule.on}#${index}`)
}

/** Comma-separated text ⇄ a list. */
export function splitList(text: string): string[] {
  return text
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean)
}

/** Bus events widget rules react to (`floormesh.core.events.EVENT_TYPES`). */
/**
 * The bus's events a widget's event may start or end on: the server's
 * `EVENT_TYPES`, which a backend test keeps this list to. Offered as suggestions; the
 * server checks what is written.
 */
export const EVENT_NAMES = [
  'alarm.acknowledged',
  'alarm.assigned',
  'alarm.closed',
  'alarm.escalated',
  'alarm.raised',
  'alarm.reactivated',
  'alarm.returned',
  'alarm.shelved',
  'alarm.silenced',
  'alarm.unshelved',
  'assignment.changed',
  'assignment.created',
  'assignment.ended',
  'attendance.cleared',
  'attendance.clock_in',
  'attendance.clock_out',
  'attendance.rejected',
  'connector.lost',
  'connector.restored',
  'door.closed',
  'door.fault',
  'door.forced',
  'door.opened',
  'entity.message',
  'entity.removed',
  'entity.updated',
  'evacuation.ended',
  'evacuation.started',
  'link.removed',
  'link.updated',
  'location.state',
  'siren.fault',
  'zone.entered',
  'zone.exited',
] as const

export const EFFECTS = ['none', 'blink', 'pulse'] as const

/** The event that ends an `until_cleared` rule when it names none (as the server does). */
export function defaultClearing(on: string): string | null {
  return on === 'zone.entered'
    ? 'zone.exited'
    : on === 'connector.lost'
      ? 'connector.restored'
      : null
}

/** A state id not taken yet: `state`, `state-2`, ... */
export function freeStateId(spec: Pick<EditableSpec, 'states'>, base = 'state'): string {
  const taken = new Set(spec.states.map((s) => s.id))
  if (!taken.has(base)) return base
  let n = 2
  while (taken.has(`${base}-${n}`)) n += 1
  return `${base}-${n}`
}

/** The sample entity of the studio's simulator and template previews, as typed in. */
export interface SampleEntity {
  status: string
  attributes: Record<string, string | boolean>
  tags: string
}

export function blankSample(): SampleEntity {
  return { status: '', attributes: {}, tags: '' }
}

/** An attribute as typed in, converted to its declared type (`undefined`: left out). */
export function typedAttribute(type: AttributeType | undefined, raw: string | boolean): unknown {
  if (typeof raw === 'boolean') return raw
  if (raw.trim() === '') return undefined
  if (type === 'number') return Number.isFinite(Number(raw)) ? Number(raw) : undefined
  if (type === 'object' || type === 'array') {
    try {
      return JSON.parse(raw) as unknown
    } catch {
      return undefined
    }
  }
  return raw
}

/** The sample as the preview API takes it. */
export function sampleEntity(
  sample: SampleEntity,
  spec: Pick<EditableSpec, 'attributes_schema'>,
): { status: string | null; attributes: Record<string, unknown>; tags: string[] } {
  return {
    status: sample.status.trim() || null,
    attributes: Object.fromEntries(
      Object.entries(sample.attributes)
        .map(([name, raw]) => [name, typedAttribute(spec.attributes_schema[name], raw)] as const)
        .filter(([, value]) => value !== undefined),
    ),
    tags: splitList(sample.tags),
  }
}
