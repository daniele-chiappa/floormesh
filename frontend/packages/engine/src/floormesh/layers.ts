/**
 * Layer selection as views define it (`layers.show` / `layers.hide`): patterns
 * match a primitive's layer name or its semantic kind, with the shell wildcards
 * `*`, `?` and `[...]` (the backend uses Python's `fnmatchcase`).
 */

import type { LayerSelection } from '@floormesh/contracts'

const cache = new Map<string, RegExp>()

export function globToRegExp(pattern: string): RegExp {
  const cached = cache.get(pattern)
  if (cached) return cached
  let source = ''
  for (let i = 0; i < pattern.length; i++) {
    const char = pattern.charAt(i)
    if (char === '*') source += '.*'
    else if (char === '?') source += '.'
    else if (char === '[') {
      const end = pattern.indexOf(']', i + 2)
      if (end < 0) {
        source += '\\['
        continue
      }
      let set = pattern.slice(i + 1, end)
      if (set.startsWith('!')) set = '^' + set.slice(1)
      source += '[' + set.replace(/\\/g, '\\\\') + ']'
      i = end
    } else source += char.replace(/[.+^${}()|\\/]/g, '\\$&')
  }
  const regexp = new RegExp(`^${source}$`, 's')
  cache.set(pattern, regexp)
  return regexp
}

function matches(patterns: readonly string[], layer: string, kind: string): boolean {
  return patterns.some((p) => {
    const regexp = globToRegExp(p)
    return regexp.test(layer) || regexp.test(kind)
  })
}

/** Whether a primitive of `layer` and `kind` is drawn: in `show` (all when empty), not in `hide`. */
export function layerVisible(
  selection: LayerSelection | null | undefined,
  layer: string,
  kind: string,
): boolean {
  if (!selection) return true
  const shown = selection.show.length === 0 || matches(selection.show, layer, kind)
  return shown && !matches(selection.hide, layer, kind)
}
