/**
 * Procedural models in the widget studio (ADR-0022), without UI: the fields of
 * a generator's parameters from its JSON Schema, and a widget's `fallback` as
 * people change it (parameters, parameters from the entity, parts).
 */

import type { Fallback, MeshGeneratorInfo } from '@floormesh/contracts'

/** One parameter of a generator, as a form shows it. */
export interface ParamField {
  name: string
  title: string
  description: string | null
  kind: 'number' | 'integer' | 'boolean' | 'choice' | 'numbers' | 'text'
  default: unknown
  min?: number
  max?: number
  /** Choices (`choice`), or how many numbers (`numbers`). */
  options?: string[]
  length?: number
}

type Schema = Record<string, unknown>

function bounds(schema: Schema): Pick<ParamField, 'min' | 'max'> {
  const low = schema.minimum ?? schema.exclusiveMinimum
  const high = schema.maximum ?? schema.exclusiveMaximum
  return {
    ...(typeof low === 'number' ? { min: low } : {}),
    ...(typeof high === 'number' ? { max: high } : {}),
  }
}

/** The fields of a generator's parameters, in the order it declares them. */
export function paramFields(generator: MeshGeneratorInfo): ParamField[] {
  const properties = (generator.params.properties ?? {}) as Record<string, Schema>
  return Object.entries(properties).map(([name, schema]) => {
    const field = {
      name,
      title: typeof schema.title === 'string' ? schema.title : name,
      description: typeof schema.description === 'string' ? schema.description : null,
      default: schema.default ?? null,
    }
    if (Array.isArray(schema.enum)) {
      return { ...field, kind: 'choice', options: schema.enum.map(String) }
    }
    if (schema.type === 'array' && Array.isArray(schema.prefixItems)) {
      const items = schema.prefixItems as Schema[]
      return { ...field, kind: 'numbers', length: items.length, ...bounds(items[0] ?? {}) }
    }
    if (schema.type === 'integer') return { ...field, kind: 'integer', ...bounds(schema) }
    if (schema.type === 'number') return { ...field, kind: 'number', ...bounds(schema) }
    if (schema.type === 'boolean') return { ...field, kind: 'boolean' }
    return { ...field, kind: 'text' }
  })
}

/** A fallback for another generator: its defaults, no parts mapped. */
export function withGenerator(generator: string): Fallback {
  return { generator, params: {}, params_from: null, parts: null }
}

/** A parameter set (or back to the generator's default with `undefined`). */
export function withParam(fallback: Fallback, name: string, value: unknown): Fallback {
  const params = { ...fallback.params } as Record<string, unknown>
  if (value === undefined) delete params[name]
  else params[name] = value
  return { ...fallback, params: params as Fallback['params'] }
}

/** A parameter taken from the entity (an expression), or not (`''`). */
export function withSource(fallback: Fallback, name: string, expression: string): Fallback {
  const sources = { ...fallback.params_from }
  if (expression.trim()) sources[name] = expression.trim()
  else delete sources[name]
  return { ...fallback, params_from: Object.keys(sources).length ? sources : null }
}

/** A generator's part drawn as one of the widget's (`''`: its own name, or `body`). */
export function withPart(fallback: Fallback, part: string, widgetPart: string): Fallback {
  const parts = { ...fallback.parts }
  if (widgetPart) parts[part] = widgetPart
  else delete parts[part]
  return { ...fallback, parts: Object.keys(parts).length ? parts : null }
}

/** The widget's part a generator's part is drawn as, when nothing maps it. */
export function defaultPart(part: string, widgetParts: readonly string[]): string | null {
  if (widgetParts.includes(part)) return part
  return widgetParts.includes('body') ? 'body' : null
}
