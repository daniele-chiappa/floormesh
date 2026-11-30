/**
 * The language a web component speaks (iteration 27, ADR-0074): the nearest `lang`, its
 * own, its containers' or the page's, when FloorMesh speaks it; English otherwise. Read at
 * each drawing, so a component whose `lang` changes speaks the new one at once.
 */
import en, { type EmbedMessages } from '@/locales/embed/en'
import it from '@/locales/embed/it'

const LANGUAGES: Readonly<Record<string, EmbedMessages>> = { en, it }

/** The language an element speaks: a tag FloorMesh has texts for (`en`, `it`). */
export function languageOf(element: Element): string {
  const tag = element.closest('[lang]')?.getAttribute('lang') || document.documentElement.lang
  const base = (tag ?? '').toLowerCase().split('-')[0] ?? ''
  return Object.prototype.hasOwnProperty.call(LANGUAGES, base) ? base : 'en'
}

/** An element's texts. */
export function textsOf(element: Element): EmbedMessages {
  return LANGUAGES[languageOf(element)] ?? en
}

/** A text with its `{name}`s filled in. */
export function fill(text: string, values: Readonly<Record<string, string | number>>): string {
  return text.replace(/\{(\w+)\}/g, (all, name: string) =>
    Object.prototype.hasOwnProperty.call(values, name) ? String(values[name]) : all,
  )
}
