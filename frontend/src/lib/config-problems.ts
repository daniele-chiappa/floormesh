/**
 * What stops a connector's definition, in the person's language (iteration 27). The server's
 * check gives each problem with its path into the definition (`config`, `subscriptions`,
 * `0`), its kind (pydantic's, or the definitions' own) and its values; these write it, or
 * give its English when the kind is not known here. Fields are named from the locale area
 * `connectorFields`, or by their key in words.
 */
import type { ConfigProblem } from '@floormesh/contracts'
import type { InjectionKey } from 'vue'

import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'

export type FieldPath = readonly (string | number)[]

/** A path as one key: `config.subscriptions.0`. */
export function pathKey(path: FieldPath): string {
  return path.join('.')
}

/** A field's name for people: from the dictionary, or its key in words. */
export function fieldLabel(key: string): string {
  const found = `connectorFields.${key}`
  if (i18n.global.te(found)) return i18n.global.t(found)
  const words = key.replace(/[_-]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** Where a problem is, in words: «Iscrizioni › 1 › Mappatura». */
export function whereText(path: FieldPath): string {
  const parts = path[0] === 'config' && path.length > 1 ? path.slice(1) : path
  return parts
    .map((part) => {
      if (typeof part === 'number') return formatNumber(part + 1)
      if (part === 'config') return i18n.global.t('schemaField.configuration')
      if (part === 'id' || part === 'type') return i18n.global.t(`configProblems.fields.${part}`)
      return fieldLabel(part)
    })
    .join(' › ')
}

/** A problem in the person's language; its English when its kind is not known here. */
export function problemText(problem: ConfigProblem): string {
  const idRule = problem.path.length === 1 && problem.path[0] === 'id'
  // A text of at least one character left empty is simply required.
  const empty = problem.type === 'string_too_short' && problem.params?.min_length === 1
  const kind = empty
    ? 'missing'
    : idRule && problem.type === 'string_pattern_mismatch'
      ? 'idPattern'
      : problem.type
  const key = `configProblems.kinds.${kind}`
  if (!i18n.global.te(key)) return problem.message
  const values = Object.fromEntries(
    Object.entries(problem.params ?? {}).map(([name, value]) => [
      name,
      typeof value === 'number' ? formatNumber(value) : String(value),
    ]),
  )
  return i18n.global.t(key, values)
}

/** The problems a form shows beside its fields. */
export interface ConfigProblems {
  /** The texts of the problems at exactly this path. */
  at(path: string): string[]
  /** Whether something at or under this path has a problem (its section opens). */
  under(path: string): boolean
}

export const CONFIG_PROBLEMS: InjectionKey<ConfigProblems> = Symbol('config problems')

/** Problems as a form asks them, from what the server's check gave. */
export function configProblems(problems: readonly ConfigProblem[]): ConfigProblems {
  const byPath = new Map<string, string[]>()
  for (const problem of problems) {
    const key = pathKey(problem.path)
    byPath.set(key, [...(byPath.get(key) ?? []), problemText(problem)])
  }
  return {
    at: (path) => byPath.get(path) ?? [],
    under: (path) => [...byPath.keys()].some((key) => key === path || key.startsWith(`${path}.`)),
  }
}
