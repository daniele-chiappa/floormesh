/**
 * Form fields from a Pydantic JSON Schema (a generator's parameters): numbers,
 * integers, text, choices, booleans and colours, with their defaults.
 */

export interface SchemaField {
  key: string
  label: string
  type: 'number' | 'integer' | 'text' | 'choice' | 'boolean' | 'color'
  options: string[]
  fallback: unknown
  description: string | null
  min: number | null
  max: number | null
}

type Schema = Record<string, unknown>

/** `anyOf: [{…}, {type: null}]` (an optional value) is the non-null branch. */
function unwrap(schema: Schema, root: Schema): Schema {
  if (typeof schema.$ref === 'string') {
    const name = schema.$ref.split('/').pop()!
    const defs = (root.$defs ?? {}) as Record<string, Schema>
    return { ...defs[name], ...schema, $ref: undefined }
  }
  const options = schema.anyOf as Schema[] | undefined
  const branch = options?.find((o) => o.type !== 'null')
  return branch ? { ...branch, default: schema.default, description: schema.description } : schema
}

export function fieldsOf(schema: Schema): SchemaField[] {
  const properties = (schema.properties ?? {}) as Record<string, Schema>
  return Object.entries(properties).map(([key, raw]) => {
    const s = unwrap(raw, schema)
    const enumeration = (s.enum as unknown[] | undefined)?.map(String)
    const type: SchemaField['type'] = enumeration
      ? 'choice'
      : s.type === 'integer'
        ? 'integer'
        : s.type === 'number'
          ? 'number'
          : s.type === 'boolean'
            ? 'boolean'
            : typeof s.pattern === 'string' && s.pattern.includes('#') // colours: "#rrggbb"
              ? 'color'
              : 'text'
    const bound = (v: unknown) => (typeof v === 'number' ? v : null)
    return {
      key,
      label: (typeof raw.title === 'string' ? raw.title : key).replace(/_/g, ' '),
      type,
      options: enumeration ?? [],
      fallback: raw.default ?? s.default ?? null,
      description:
        typeof raw.description === 'string'
          ? raw.description
          : typeof s.description === 'string'
            ? s.description
            : null,
      min: bound(s.minimum) ?? bound(s.exclusiveMinimum),
      max: bound(s.maximum) ?? bound(s.exclusiveMaximum),
    }
  })
}

/** A value typed in a form; `undefined` (use the default) when empty or unreadable. */
export function readField(field: SchemaField, raw: string | boolean): unknown {
  if (field.type === 'boolean') return raw === true || raw === 'true'
  if (typeof raw !== 'string' || raw.trim() === '') return undefined
  if (field.type === 'number' || field.type === 'integer') {
    const value = Number(raw)
    if (!Number.isFinite(value)) return undefined
    return field.type === 'integer' ? Math.round(value) : value
  }
  return raw
}
