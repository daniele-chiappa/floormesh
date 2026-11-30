/**
 * What the view editor offers to pick instead of a syntax to write: the kinds of entity the
 * widget library draws, and the layers and zones of the scenes of the view's maps; how a
 * layer's tick changes the view's `layers`; and which field a problem of the definition
 * belongs to, to say it there.
 */
import type { FloorScene, LayerSelection, WidgetEntry } from '@floormesh/contracts'
import { layerVisible } from '@floormesh/engine'

/** A kind of entity to filter on, with the names of the widgets that draw it. */
export interface KindChoice {
  kind: string
  names: string[]
}

/** The kinds the library's entity widgets draw, by name; a kind drawn by two, once. */
export function kindChoices(widgets: readonly WidgetEntry[]): KindChoice[] {
  const byKind = new Map<string, Set<string>>()
  for (const widget of widgets) {
    if (widget.type !== 'entity' || !widget.kind) continue
    const names = byKind.get(widget.kind) ?? new Set<string>()
    names.add(widget.name?.trim() || widget.kind)
    byKind.set(widget.kind, names)
  }
  return [...byKind]
    .map(([kind, names]) => ({ kind, names: [...names].sort((a, b) => a.localeCompare(b)) }))
    .sort((a, b) => a.names[0]!.localeCompare(b.names[0]!))
}

/** A layer of the maps' scenes, with the kinds of shape drawn in it. */
export interface LayerChoice {
  layer: string
  kinds: string[]
}

/** A zone of the maps' scenes: its id and, when it has one, its name. */
export interface ZoneChoice {
  id: string
  name: string | null
}

/** The layers and zones of some scenes, each once, in order. */
export function sceneChoices(scenes: readonly FloorScene[]): {
  layers: LayerChoice[]
  zones: ZoneChoice[]
} {
  const layers = new Map<string, Set<string>>()
  const zones = new Map<string, string | null>()
  for (const scene of scenes)
    for (const primitive of scene.primitives) {
      const kinds = layers.get(primitive.layer) ?? new Set<string>()
      kinds.add(primitive.kind)
      layers.set(primitive.layer, kinds)
      if (primitive.kind === 'zone' && !zones.get(primitive.id)) {
        const name = primitive.properties?.name
        zones.set(primitive.id, typeof name === 'string' && name.trim() ? name : null)
      }
    }
  return {
    layers: [...layers]
      .map(([layer, kinds]) => ({ layer, kinds: [...kinds].sort() }))
      .sort((a, b) => a.layer.localeCompare(b.layer)),
    zones: [...zones]
      .map(([id, name]) => ({ id, name }))
      .sort((a, b) => (a.name ?? a.id).localeCompare(b.name ?? b.id)),
  }
}

/**
 * Whether a layer is drawn: shown when any of its kinds of shape is; `locked` when a pattern
 * of `hide` other than its own name hides it, which a tick cannot undo.
 */
export function layerState(
  selection: LayerSelection,
  choice: LayerChoice,
): 'shown' | 'hidden' | 'locked' {
  const kinds = choice.kinds.length ? choice.kinds : ['']
  if (kinds.some((kind) => layerVisible(selection, choice.layer, kind))) return 'shown'
  const others = { show: [], hide: selection.hide.filter((p) => p !== choice.layer) }
  return kinds.some((kind) => layerVisible(others, choice.layer, kind)) ? 'hidden' : 'locked'
}

/**
 * The view's layers once a layer is ticked or unticked: unticked, its name goes in `hide`;
 * ticked, it leaves `hide`, and joins `show` when `show` lists what is drawn without it.
 */
export function tickLayer(
  selection: LayerSelection,
  choice: LayerChoice,
  shown: boolean,
): LayerSelection {
  if (!shown)
    return selection.hide.includes(choice.layer)
      ? selection
      : { show: selection.show, hide: [...selection.hide, choice.layer] }
  const hide = selection.hide.filter((p) => p !== choice.layer)
  const kinds = choice.kinds.length ? choice.kinds : ['']
  const drawn = kinds.some((kind) =>
    layerVisible({ show: selection.show, hide: [] }, choice.layer, kind),
  )
  return { show: drawn ? selection.show : [...selection.show, choice.layer], hide }
}

/** Comma-separated text to a list, as people write one: `agv, forklift`. */
export function listOf(text: string): string[] {
  return [
    ...new Set(
      text
        .split(',')
        .map((v) => v.trim())
        .filter(Boolean),
    ),
  ]
}

/** The fields of the editor a problem of the definition is said next to. */
export type ViewField =
  'id' | 'title' | 'maps' | 'minCount' | 'plinth' | 'where' | 'kinds' | 'layers' | 'search'

const FIELDS: readonly [string, ViewField][] = [
  ['id', 'id'],
  ['title', 'title'],
  ['maps', 'maps'],
  ['privacy.min_count', 'minCount'],
  ['walls.plinth', 'plinth'],
  ['filters.where', 'where'],
  ['filters', 'kinds'],
  ['layers', 'layers'],
  ['search', 'search'],
]

/** The field a problem's path (`maps`, `privacy.min_count`, `filters.kinds.0`) is about. */
export function fieldOf(path: string): ViewField | null {
  for (const [prefix, field] of FIELDS)
    if (path === prefix || path.startsWith(`${prefix}.`)) return field
  return null
}
