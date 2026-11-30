/**
 * No English sentence written in a script (ADR-0074): what a person reads comes from
 * `src/locales`. The lint checks templates; this checks scripts, by a rule of thumb: a string
 * of two words or more, one of them a lower-case word, that is not markup, a path, a pattern
 * or a style. What looks like a sentence but is not one for a person is listed in
 * `NOT_TEXTS`, with why.
 */
import { describe, expect, it } from 'vitest'

const SOURCES = {
  ...import.meta.glob(['../**/*.{ts,vue}', '!../**/__tests__/**', '!../locales/**'], {
    query: '?raw',
    import: 'default',
    eager: true,
  }),
  ...import.meta.glob(
    ['../../packages/engine/src/**/*.ts', '!../../packages/engine/src/**/__tests__/**'],
    { query: '?raw', import: 'default', eager: true },
  ),
} as Record<string, string>

/** `../pages/X.vue` → `src/pages/X.vue`; `../../packages/…` → `packages/…`. */
const pathOf = (key: string) => key.replace(/^\.\.\/\.\.\//, '').replace(/^\.\.\//, 'src/')

/**
 * Files English on purpose: the engine's own words, which an application replaces with its
 * language's (`setEngineTexts`, src/lib/engine-texts.ts).
 */
const ENGLISH_ON_PURPOSE = ['packages/engine/src/floormesh/texts.ts']

/**
 * Strings that read like English but no person reads them, by file: keys of a lookup whose
 * values are translated, names of keys, kinds of geometry, undo labels the editor never
 * shows.
 */
const NOT_TEXTS: Record<string, readonly string[]> = {
  'src/embed/alarms.ts': [
    // The box's CSS classes when it shows a note instead of its content.
    'body note',
  ],
  'src/embed/card.ts': [
    // The box's CSS classes when it shows a note instead of its content.
    'body note',
  ],
  'src/embed/entity.ts': [
    // The box's CSS classes when it shows a note instead of its content.
    'body note',
  ],
  'src/lib/config-problems.ts': [
    // The description of an injection key's symbol, for developers' tools only.
    'config problems',
  ],
  'src/components/editor/PropertiesPanel.vue': [
    // The engine's answers, as keys of their translations (`BUILDING_PROBLEMS`).
    'Select walls only.',
    'Some of these walls are a building’s already.',
    'These walls do not close one ring.',
    // Labels of the editor's history: the toolbar's undo has a title of its own.
    'Flip the opening',
    'Reverse the ${what}',
  ],
  'src/pages/MapEditorPage.vue': ['Zone from union', 'Convert to sketch'],
  // Labels of a cable's history: its editor's undo and redo show none.
  'src/components/CableEditor.vue': ['Move a point', 'Follow walls'],
  'src/lib/cable-edit.ts': ['Add a point', 'Replace the points'],
  // The engine's: labels of the editor's history (never shown: the undo has a title of its
  // own), errors of a program misusing it, and its answers about buildings, which are keys
  // of their translations (`BUILDING_PROBLEMS`, above).
  'packages/engine/src/floormesh/editor/arrange.ts': ['Rack row of ${options.count}'],
  'packages/engine/src/floormesh/editor/buildings.ts': ['Move building'],
  'packages/engine/src/floormesh/editor/commands.ts': [
    'Move vertex',
    'Add vertex',
    'Remove vertex',
    'Edit properties',
  ],
  'packages/engine/src/floormesh/editor/connect.ts': ['Move face'],
  'packages/engine/src/floormesh/editor/controller.ts': ['Move opening'],
  'packages/engine/src/floormesh/editor/dimensions.ts': ['Set length'],
  'packages/engine/src/floormesh/editor/document.ts': [
    'duplicate item id ${item.id}',
    'unknown item ${item.id}',
  ],
  'packages/engine/src/floormesh/editor/network.ts': [
    'Cut wall',
    'Make a building',
    'Select walls only.',
    'Some of these walls are a building’s already.',
    'These walls do not close one ring.',
  ],
  'packages/engine/src/floormesh/editor/opening-tool.ts': ['Add opening'],
  'packages/engine/src/floormesh/editor/shapes.ts': [
    'no vertex ${path.ring}/${path.index}',
    'a point has no edges',
    'cannot insert at ${path.ring}/${path.index}',
  ],
  'packages/engine/src/floormesh/editor/stairs-tool.ts': ['Add a ramp', 'Add stairs'],
  'packages/engine/src/floormesh/editor/wall-tool.ts': ['Add walls'],
  'packages/engine/src/floormesh/widgets.ts': ['cannot list widgets: HTTP ${response.status}'],
  'src/lib/editor-session.ts': ['Convert to sketch'],
  // The manifest's own words, in a sentence saying what the import cannot show.
  'src/lib/drawing-import.ts': ['crop: a polygon'],
  // Refusals and errors told to the host page over `postMessage` (ADR-0035): the embedding
  // protocol's messages, for its developers, in English as the server's are.
  'src/components/LiveMap.vue': [
    'There is no location ${first.code} here.',
    'There is no floor ${floorId} in this view.',
    'The map is not open yet.',
    'There is no entity ${entity} in this view.',
    'There is no floor ${place.floor} in this view.',
    'The view keeps its walls.',
    '${entity} has no ${message.template} template.',
  ],
  'src/pages/ViewPage.vue': [
    'The view is not open yet.',
    'Not a valid ${type} message of version 1.',
  ],
  'src/lib/embed.ts': [
    "The page's FloorMesh session does not reach the view: FloorMesh and the page must be on the same site.",
  ],
  // A CSS gradient, the legend's colours.
  'src/lib/heatmaps.ts': ["linear-gradient(to right, ${stops.join(', ')})"],
  // A CSS transform: where an anchored window lies on the map.
  'src/components/EntityWindow.vue': ['translate(${at.x}px, ${at.y}px)'],
  // A symbol's description, for whoever debugs: what a source's text parsed to when not JSON.
  'src/components/CardEditor.vue': ['not JSON'],
  // A WebSocket's close reason, sent to the server for its log: no page shows it.
  'src/api/live.ts': ['unsupported protocol'],
}

const LITERAL = /'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\]|\\.)*)`/g
const INTERPOLATION = /\$\{(?:[^{}]|\{[^{}]*\})*\}/g

/** A string a person would read as an English sentence or phrase. */
export function sentence(text: string): boolean {
  const plain = text.replace(INTERPOLATION, '').trim()
  // Markup, patterns, paths, styles, selectors: not words for a person.
  if (
    /[<>{};=[\]]|\\[a-z]|https?:|rgba?\(|var\(--|^[@./#]|\d(px|em|rem)\b|sans-serif/.test(plain)
  ) {
    return false
  }
  if (!plain.includes(' ') || /^[a-z-]+(, *[a-z-]+)+$/.test(plain)) return false
  const words = plain.match(/\b[A-Za-z]{2,}\b/g) ?? []
  return words.length >= 2 && words.some((w) => /^[a-z]{3,}$/.test(w))
}

/** The code of a module, or the `<script>` of a component, without comments or imports. */
function code(path: string, source: string): string {
  const script = path.endsWith('.vue')
    ? [...source.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)].map((m) => m[1]).join('\n')
    : source
  return script
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .replace(/^\s*(import|export) [^\n]* from [^\n]*$/gm, '')
    .replace(/(^|[^:'"`])\/\/[^\n]*/g, '$1')
}

function sentencesOf(path: string, source: string): string[] {
  const skip = new Set(NOT_TEXTS[path] ?? [])
  const found: string[] = []
  for (const match of code(path, source).matchAll(LITERAL)) {
    const text = match[1] ?? match[2] ?? match[3] ?? ''
    if (sentence(text) && !skip.has(text)) found.push(text)
  }
  return found
}

describe('scripts', () => {
  const skipped = new Set(ENGLISH_ON_PURPOSE)

  it('put together no English sentence', () => {
    const left: Record<string, string[]> = {}
    for (const [key, source] of Object.entries(SOURCES)) {
      const path = pathOf(key)
      // The engine's labs are pages for developers (`lab/*.html`), not for people.
      if (skipped.has(path) || path.endsWith('.d.ts') || /\/(generated|lab)\//.test(path)) continue
      const found = sentencesOf(path, source)
      if (found.length) left[path] = found
    }
    expect(left).toEqual({})
  })

  it('list only files that exist, and exceptions that are still there', () => {
    const paths = new Set(Object.keys(SOURCES).map(pathOf))
    expect([...skipped].filter((p) => !paths.has(p))).toEqual([])
    const stale = Object.entries(NOT_TEXTS).flatMap(([path, texts]) => {
      const source = Object.entries(SOURCES).find(([key]) => pathOf(key) === path)?.[1] ?? ''
      const literals = [...code(path, source).matchAll(LITERAL)].map(
        (m) => m[1] ?? m[2] ?? m[3] ?? '',
      )
      return texts.filter((t) => !literals.includes(t)).map((t) => `${path}: ${t}`)
    })
    expect(stale).toEqual([])
  })

  it('tell a sentence from what is not one', () => {
    expect(sentence('Saved (revision ${info.value.revision}).')).toBe(true)
    expect(sentence('takes no stairs')).toBe(true)
    expect(sentence('Escape')).toBe(false)
    expect(sentence('mapPage.leftOut.${why}')).toBe(false)
    expect(sentence("maps/${safe || 'drawing'}")).toBe(false)
    expect(sentence('rgb(${grey}, ${grey}, ${grey})')).toBe(false)
    expect(sentence('<div class="body" part="body"></div>')).toBe(false)
    expect(sentence('Point Polygon')).toBe(false)
    expect(sentence('11px/1.2 system-ui, sans-serif')).toBe(false)
    expect(sentence('path, rect, circle, ellipse')).toBe(false)
    expect(sentence('input, textarea, [contenteditable]')).toBe(false)
    expect(sentence('sketch/${floor}.geojson')).toBe(false)
  })
})
