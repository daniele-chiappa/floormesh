/**
 * Ids for URLs, made from a title: «Magazzino Nord — lato est» → `magazzino-nord-lato-est`.
 * What the server takes: lower-case letters, digits, `.`, `_` and `-`, starting with a
 * letter or a digit, 128 characters at most.
 */

export const SLUG = /^[a-z0-9][a-z0-9._-]*$/
const MAX = 64 // well within the server's 128, and short enough to read in a URL

/** The id a title makes; `fallback` when it has no letter or digit to make one of. */
export function slugOf(title: string, fallback = 'map'): string {
  const slug = title
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '') // à → a, ç → c
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, MAX)
    .replace(/-+$/, '')
  return slug || fallback
}

/** `slug`, or the first of `slug-2`, `slug-3`… that none of `taken` is. */
export function freeSlug(slug: string, taken: ReadonlySet<string>): string {
  if (!taken.has(slug)) return slug
  for (let n = 2; ; n++) {
    const tail = `-${n}`
    const candidate = `${slug.slice(0, MAX - tail.length)}${tail}`
    if (!taken.has(candidate)) return candidate
  }
}
