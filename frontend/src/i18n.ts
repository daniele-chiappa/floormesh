/**
 * The interface's languages (ADR-0074): English, the source and the fallback, and Italian.
 * The first time, the browser's languages choose; a choice made since is kept in this
 * browser. Messages are compiled when first used, without `eval`, as the pages' Content
 * Security Policy asks.
 */
import { createI18n } from 'vue-i18n'

import en, { type Messages } from '@/locales/en'
import it from '@/locales/it'

declare module 'vue-i18n' {
  // The keys `t()` takes are those of the English texts.
  // eslint-disable-next-line @typescript-eslint/no-empty-object-type
  export interface DefineLocaleMessage extends Messages {}
}

export const LOCALES = ['en', 'it'] as const
export type Locale = (typeof LOCALES)[number]

const KEPT = 'floormesh.locale'

export const isLocale = (value: unknown): value is Locale =>
  typeof value === 'string' && (LOCALES as readonly string[]).includes(value)

/** The first of `wanted` (language tags, the browser's first) FloorMesh speaks; English otherwise. */
export function pickLocale(wanted: readonly string[]): Locale {
  for (const tag of wanted) {
    const base = tag.toLowerCase().split('-')[0]
    if (isLocale(base)) return base
  }
  return 'en'
}

function kept(): Locale | null {
  try {
    const value = localStorage.getItem(KEPT)
    return isLocale(value) ? value : null
  } catch {
    return null // no storage: the browser's languages choose
  }
}

function browsers(): readonly string[] {
  if (typeof navigator === 'undefined') return []
  return navigator.languages?.length ? navigator.languages : [navigator.language]
}

/** The language the browser's languages choose, whatever was chosen since. */
export function browserLocale(): Locale {
  return pickLocale(browsers())
}

/**
 * The language a page embedding a view asks for (`?embed=1&lang=it`, from
 * `<floormesh-map>`): the frame speaks it over any choice, without keeping it.
 */
export function askedLocale(
  search: string = typeof location === 'undefined' ? '' : location.search,
): Locale | null {
  const query = new URLSearchParams(search)
  const tag = query.get('embed') === '1' ? query.get('lang') : null
  return tag ? pickLocale([tag]) : null
}

export const i18n = createI18n({
  legacy: false,
  locale: askedLocale() ?? kept() ?? pickLocale(browsers()),
  fallbackLocale: 'en',
  messages: { en, it },
})

/** The language the interface speaks now. */
export function currentLocale(): Locale {
  return i18n.global.locale.value as Locale
}

/** Forget the language chosen in this browser: the browser's languages choose again. */
export function forgetLocale(): void {
  try {
    localStorage.removeItem(KEPT)
  } catch {
    // no storage: nothing was kept
  }
  setLocale(browserLocale(), false)
}

/** Speak `locale` from now on: the texts, the page's `lang`, and, with `keep`, in this browser. */
export function setLocale(locale: Locale, keep = true): void {
  i18n.global.locale.value = locale
  if (typeof document !== 'undefined') document.documentElement.lang = locale
  if (!keep) return
  try {
    localStorage.setItem(KEPT, locale)
  } catch {
    // no storage: the choice lasts as long as the page
  }
}
