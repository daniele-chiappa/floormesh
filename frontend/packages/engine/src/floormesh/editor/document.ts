/**
 * What the editor edits: ordered items with an id, a geometry and properties.
 *
 * Commands, undo/redo, selection, hit-testing and snapping only use
 * `EditorDocument`, so they work for a floor's sketch (`SketchModel`) and for
 * other drawn things, such as the waypoints of a cable later on. Items are
 * immutable: an edit replaces an item, so hosts can compare by identity.
 */

import type { SketchDocument, SketchGeometry, SketchProperties } from '@floormesh/contracts'
import { Emitter } from '../../core/events'

export interface EditorItem {
  readonly id: string
  readonly geometry: SketchGeometry
  readonly properties: SketchProperties
}

export interface DocumentEvents extends Record<string, unknown> {
  /** Items added, replaced or removed. */
  change: { ids: readonly string[] }
}

export interface EditorDocument {
  /** Item ids in drawing order (later ones on top). */
  ids(): readonly string[]
  get(id: string): EditorItem | undefined
  indexOf(id: string): number
  /** Add an item at `index` (default: on top). */
  insert(item: EditorItem, index?: number): void
  replace(item: EditorItem): void
  remove(id: string): { item: EditorItem; index: number } | undefined
  /**
   * Run `changes` as one change: the listeners hear of it once, with every id it touched,
   * once it is done (a command of a thousand items does not refresh the editor a thousand
   * times). Nested batches are one.
   */
  batch<T>(changes: () => T): T
  /** A new id, unused in the document nor in `taken` (ids given to items not added yet). */
  newId(prefix: string, taken?: ReadonlySet<string>): string
  on<K extends keyof DocumentEvents>(
    event: K,
    listener: (payload: DocumentEvents[K]) => void,
  ): () => void
}

/** Ids as the backend accepts them (`Identifier`), and a prefix for generated ones. */
const ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/

export function idPrefix(layer: string): string {
  // From its first letter or digit to its last one: a pattern that trims the end with
  // `[-._]+$` takes quadratic time on a long run of dashes inside the name.
  const kept = layer.toLowerCase().replace(/[^a-z0-9._-]+/g, '-')
  return kept.match(/[a-z0-9](?:.*[a-z0-9])?/)?.[0] ?? 'item'
}

/** A floor's sketch: GeoJSON features, each with an id (given on load if missing). */
export class SketchModel implements EditorDocument {
  private readonly order: string[] = []
  private readonly items = new Map<string, EditorItem>()
  private readonly events = new Emitter<DocumentEvents>()
  private reserved = new Set<string>()
  /** The ids a batch has touched so far, while it runs. */
  private pending: Set<string> | null = null

  static from(document: SketchDocument): SketchModel {
    const model = new SketchModel()
    for (const feature of document.features ?? []) {
      const own = feature.properties.id
      const id =
        typeof own === 'string' && ID.test(own) && !model.items.has(own)
          ? own
          : model.newId(idPrefix(feature.properties.layer))
      model.insert({ id, geometry: feature.geometry, properties: { ...feature.properties, id } })
    }
    return model
  }

  toDocument(): SketchDocument {
    return {
      type: 'FeatureCollection',
      features: this.order.map((id) => {
        const item = this.items.get(id)!
        return {
          type: 'Feature',
          geometry: item.geometry,
          properties: { ...item.properties, id },
        }
      }),
    }
  }

  ids(): readonly string[] {
    return this.order
  }

  get(id: string): EditorItem | undefined {
    return this.items.get(id)
  }

  indexOf(id: string): number {
    return this.order.indexOf(id)
  }

  insert(item: EditorItem, index = this.order.length): void {
    if (this.items.has(item.id)) throw new Error(`duplicate item id ${item.id}`)
    this.items.set(item.id, withId(item))
    this.order.splice(Math.max(0, Math.min(index, this.order.length)), 0, item.id)
    this.changed(item.id)
  }

  replace(item: EditorItem): void {
    if (!this.items.has(item.id)) throw new Error(`unknown item ${item.id}`)
    this.items.set(item.id, withId(item))
    this.changed(item.id)
  }

  remove(id: string): { item: EditorItem; index: number } | undefined {
    const item = this.items.get(id)
    if (!item) return undefined
    const index = this.order.indexOf(id)
    this.order.splice(index, 1)
    this.items.delete(id)
    this.changed(id)
    return { item, index }
  }

  batch<T>(changes: () => T): T {
    if (this.pending) return changes()
    const pending = (this.pending = new Set<string>())
    try {
      return changes()
    } finally {
      this.pending = null
      if (pending.size) this.events.emit('change', { ids: [...pending] })
    }
  }

  private changed(id: string): void {
    if (this.pending) this.pending.add(id)
    else this.events.emit('change', { ids: [id] })
  }

  newId(prefix: string, taken?: ReadonlySet<string>): string {
    for (let n = 1; ; n++) {
      const candidate = `${prefix}-${n}`
      if (!this.items.has(candidate) && !this.reserved.has(candidate) && !taken?.has(candidate))
        return candidate
    }
  }

  /**
   * Ids new items must not take: those of the floor's drawings, which are built
   * first and would keep them (the sketch's shape would be built under another id).
   */
  reserve(ids: Iterable<string>): void {
    this.reserved = new Set(ids)
  }

  on<K extends keyof DocumentEvents>(
    event: K,
    listener: (payload: DocumentEvents[K]) => void,
  ): () => void {
    return this.events.on(event, listener)
  }
}

function withId(item: EditorItem): EditorItem {
  return item.properties.id === item.id
    ? item
    : { ...item, properties: { ...item.properties, id: item.id } }
}
