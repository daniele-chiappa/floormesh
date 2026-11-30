/**
 * What a draft's checks and builds say, in the person's language (ADR-0074). The server
 * gives each sentence as a key and its values beside its English (`Issue.phrase`,
 * `FloorBuildInfo.warning_phrases`); the English of every key, and the decimals its numbers
 * are written with, are in contracts/phrases.json. The texts are the locale area `phrases`.
 */
import type { Phrase } from '@floormesh/contracts'
import book from '../../../contracts/phrases.json'
import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'

/** The English of each key, as the server writes it (`str.format`). */
export const PHRASE_ENGLISH: Readonly<Record<string, string>> = book.english
const DIGITS: Readonly<Record<string, Readonly<Record<string, number>>>> = book.digits

/** What joins the sentences of a value that is a list of them, as the server's English. */
const LIST = '; '

/** Values that name a kind of thing (`rack`, `sectional door`), written from `phrases.kinds`. */
const KINDS: ReadonlySet<string> = new Set(['kind', 'solidKind'])

type Value = NonNullable<Phrase['params'][string]>

function known(key: string): boolean {
  return Object.prototype.hasOwnProperty.call(PHRASE_ENGLISH, key)
}

/** Whether this page knows a phrase and every phrase inside it. */
function knownAll(phrase: Phrase): boolean {
  return (
    known(phrase.key) &&
    Object.values(phrase.params ?? {}).every((value) => {
      if (Array.isArray(value)) return value.every(knownAll)
      return typeof value === 'object' && value !== null ? knownAll(value) : true
    })
  )
}

/** A kind in the person's language; as it is when the language has no word for it. */
function kindName(kind: string): string {
  const key = `phrases.kinds.${kind.split(' ').join('_')}`
  return i18n.global.te(key) ? i18n.global.t(key) : kind
}

/**
 * A value as the language writes it: a number with the decimals of the English and, as the
 * server's English, no thousands' separator; a sentence inside the phrase written too.
 */
function written(name: string, value: Value, digits: Readonly<Record<string, number>>): string {
  if (Array.isArray(value)) return value.map(sentence).join(LIST)
  if (typeof value === 'object') return sentence(value)
  if (typeof value === 'string') return KINDS.has(name) ? kindName(value) : value
  const d = digits[name]
  return formatNumber(
    value,
    d === undefined
      ? { useGrouping: false }
      : { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: false },
  )
}

/** A phrase written, its plural chosen by `n`. */
function sentence(phrase: Phrase): string {
  const digits = DIGITS[phrase.key] ?? {}
  const given: Record<string, string> = {}
  for (const [name, value] of Object.entries(phrase.params ?? {})) {
    if (value !== undefined && value !== null) given[name] = written(name, value, digits)
  }
  const n = phrase.params?.n
  const key = `phrases.${phrase.key}`
  return typeof n === 'number' ? i18n.global.t(key, given, n) : i18n.global.t(key, given)
}

/**
 * A sentence a check or a build gave, in the person's language: from its phrase (`n`, when
 * it is a number, chooses the plural; a kind is named in the language; a sentence inside it
 * is written too), or its English when it has none (a generator of another distribution, a
 * build stored before) or one this page does not know. A generator's warning names its
 * layer first.
 */
export function phraseText(phrase: Phrase | null | undefined, english: string): string {
  if (!phrase || !knownAll(phrase)) return english
  const text = sentence(phrase)
  const layer = phrase.params?.layer
  return phrase.key.startsWith('warning.') && typeof layer === 'string'
    ? i18n.global.t('phrases.onLayer', { layer, text })
    : text
}

/** A build's warnings in the person's language, each from its phrase beside it, if any. */
export function phrasesText(
  english: readonly string[],
  phrases: readonly (Phrase | null)[] | undefined,
): string[] {
  return english.map((text, i) => phraseText(phrases?.[i], text))
}
