/**
 * Reversible edits and their history (undo/redo).
 *
 * A command records the items before and after, so applying and reverting it
 * is exact whatever it did. Commands with the same `mergeKey` in a row (the
 * steps of one drag) merge into one history entry.
 */

import type { SketchProperties } from '@floormesh/contracts'
import { Emitter } from '../../core/events'
import type { EditorDocument, EditorItem } from './document'
import type { Pt } from '../../core/editor/geometry'
import * as shapes from './shapes'
import { bulgesOf } from './arcs'
import { heightsOf, keptHeights, tallerOf } from './heights'
import { texts } from '../texts'

export interface Command {
  readonly label: string
  readonly mergeKey?: string
  apply(document: EditorDocument): void
  revert(document: EditorDocument): void
}

/** Items replaced by new versions of themselves (same ids). */
export class Replace implements Command {
  constructor(
    readonly label: string,
    readonly before: readonly EditorItem[],
    readonly after: readonly EditorItem[],
    readonly mergeKey?: string,
  ) {}

  apply(document: EditorDocument): void {
    for (const item of this.after) document.replace(item)
  }

  revert(document: EditorDocument): void {
    for (const item of this.before) document.replace(item)
  }

  /** This edit followed by `next`, as one. */
  followedBy(next: Replace): Replace {
    const after = new Map(this.after.map((i) => [i.id, i]))
    for (const item of next.after) after.set(item.id, item)
    const before = new Map(this.before.map((i) => [i.id, i]))
    for (const item of next.before) if (!before.has(item.id)) before.set(item.id, item)
    return new Replace(this.label, [...before.values()], [...after.values()], this.mergeKey)
  }
}

export class Add implements Command {
  readonly label: string

  constructor(
    readonly items: readonly EditorItem[],
    label?: string,
  ) {
    this.label = label ?? (items.length === 1 ? 'Add' : `Add ${items.length}`)
  }

  apply(document: EditorDocument): void {
    for (const item of this.items) document.insert(item)
  }

  revert(document: EditorDocument): void {
    for (const item of [...this.items].reverse()) document.remove(item.id)
  }
}

/** Several edits as one step: applied in order, undone in reverse. */
export class Batch implements Command {
  constructor(
    readonly label: string,
    readonly steps: readonly Command[],
  ) {}

  apply(document: EditorDocument): void {
    for (const step of this.steps) step.apply(document)
  }

  revert(document: EditorDocument): void {
    for (const step of [...this.steps].reverse()) step.revert(document)
  }
}

export class Remove implements Command {
  readonly label: string
  private removed: { item: EditorItem; index: number }[] = []

  constructor(readonly ids: readonly string[]) {
    this.label = ids.length === 1 ? 'Delete' : `Delete ${ids.length}`
  }

  apply(document: EditorDocument): void {
    // Highest index first, so that restoring in reverse puts everything back in place.
    const ordered = [...this.ids].sort((a, b) => document.indexOf(b) - document.indexOf(a))
    this.removed = ordered.flatMap((id) => document.remove(id) ?? [])
  }

  revert(document: EditorDocument): void {
    for (const { item, index } of [...this.removed].reverse()) document.insert(item, index)
  }
}

/** A new id for an item, in place (views and checks refer to shapes by id). */
export class Rename implements Command {
  readonly label = 'Rename'

  constructor(
    readonly from: string,
    readonly to: string,
  ) {}

  apply(document: EditorDocument): void {
    this.swap(document, this.from, this.to)
  }

  revert(document: EditorDocument): void {
    this.swap(document, this.to, this.from)
  }

  private swap(document: EditorDocument, from: string, to: string): void {
    const removed = document.remove(from)
    if (!removed) return
    const { item, index } = removed
    document.insert({ ...item, id: to, properties: { ...item.properties, id: to } }, index)
  }
}

const ID = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/

/** Why `to` cannot be the new id of `from`, or `null` if it can. */
export function renameProblem(document: EditorDocument, from: string, to: string): string | null {
  if (to === from) return null
  if (!ID.test(to)) return texts().idRule()
  if (document.get(to)) return texts().idTaken(to)
  return null
}

export function rename(document: EditorDocument, from: string, to: string): Rename | null {
  return document.get(from) && to !== from && !renameProblem(document, from, to)
    ? new Rename(from, to)
    : null
}

// --- builders: compute the new items, return a command (or null if nothing changes) -------

function items(document: EditorDocument, ids: readonly string[]): EditorItem[] {
  return ids.flatMap((id) => document.get(id) ?? [])
}

export function translate(
  document: EditorDocument,
  ids: readonly string[],
  dx: number,
  dy: number,
  mergeKey?: string,
): Replace | null {
  const before = items(document, ids)
  if (!before.length || (dx === 0 && dy === 0)) return null
  const after = before.map((i) => ({ ...i, geometry: shapes.translate(i.geometry, dx, dy) }))
  return new Replace('Move', before, after, mergeKey)
}

/** Rotates shapes about `pivot`; points (fixtures) also turn by their `rotation` property. */
export function rotate(
  document: EditorDocument,
  ids: readonly string[],
  pivot: Pt,
  degrees: number,
  mergeKey?: string,
): Replace | null {
  const before = items(document, ids)
  if (!before.length || degrees === 0) return null
  const radians = (degrees * Math.PI) / 180
  const after = before.map((item) => {
    const geometry = shapes.rotate(item.geometry, pivot, radians)
    if (item.geometry.type !== 'Point') return { ...item, geometry }
    const rotation = normalizeDegrees((item.properties.rotation ?? 0) + degrees)
    return { ...item, geometry, properties: { ...item.properties, rotation } }
  })
  return new Replace('Rotate', before, after, mergeKey)
}

export function setVertex(
  document: EditorDocument,
  id: string,
  path: shapes.VertexPath,
  point: Pt,
  mergeKey?: string,
): Replace | null {
  const item = document.get(id)
  if (!item) return null
  const geometry = shapes.setVertex(item.geometry, path, point)
  return new Replace('Move vertex', [item], [{ ...item, geometry }], mergeKey)
}

export function insertVertex(
  document: EditorDocument,
  id: string,
  path: shapes.VertexPath,
  point: Pt,
): Replace | null {
  const item = document.get(id)
  if (!item) return null
  const geometry = shapes.insertVertex(item.geometry, path, point)
  // A wall's arc cut in two: two arcs of half its angle each; its height, both halves'.
  const bulges = bulgesOf(item)
  const heights = heightsOf(item)
  const segment = path.index - 1
  const twice = <T>(values: readonly T[], half: (value: T) => T): T[] => [
    ...values.slice(0, segment),
    half(values[segment]!),
    half(values[segment]!),
    ...values.slice(segment + 1),
  ]
  let properties = item.properties
  if (bulges && path.ring === 0) properties = { ...properties, bulges: twice(bulges, halfBulge) }
  if (heights && path.ring === 0) properties = { ...properties, heights: twice(heights, (h) => h) }
  return new Replace('Add vertex', [item], [{ ...item, geometry, properties }])
}

/** The bulge of each half of an arc. */
function halfBulge(bulge: number): number {
  return Math.round(Math.tan(Math.atan(bulge) / 2) * 1e6) / 1e6 + 0
}

/**
 * A vertex taken away. A wall's two segments about it make one straight segment, as high as
 * the taller (`own`, the wall's height as built, standing for a segment that says none).
 */
export function removeVertex(
  document: EditorDocument,
  id: string,
  path: shapes.VertexPath,
  own = 3,
): Replace | null {
  const item = document.get(id)
  const geometry = item ? shapes.removeVertex(item.geometry, path) : null
  if (!item || !geometry) return null
  const closed = item.geometry.type === 'Polygon'
  /** The segments' values, the two about the vertex made one. */
  const merged = <T>(values: readonly T[], one: (before: T, after: T) => T): T[] => {
    const kept = [...values]
    const count = kept.length
    const after = path.index % count
    const before = closed ? (path.index - 1 + count) % count : path.index - 1
    if (after < count && (closed || path.index < count)) {
      if (before >= 0) kept[before] = one(kept[before]!, kept[after]!)
      kept.splice(after, 1)
    } else kept.splice(before, 1)
    return kept
  }
  const properties: Record<string, unknown> = { ...item.properties }
  const bulges = bulgesOf(item)
  const heights = heightsOf(item)
  if (bulges && path.ring === 0) {
    const kept = merged(bulges, () => 0)
    properties.bulges = kept.some((b) => b !== 0) ? kept : undefined
  }
  if (heights && path.ring === 0)
    properties.heights = keptHeights(merged(heights, (a, b) => tallerOf(a, b, own)))
  for (const key of ['bulges', 'heights'])
    if (key in properties && properties[key] === undefined) delete properties[key]
  return new Replace(
    'Remove vertex',
    [item],
    [{ ...item, geometry, properties: properties as EditorItem['properties'] }],
  )
}

/** Put a point item at `point`, with `patch` merged into its properties (`undefined` removes). */
export function place(
  document: EditorDocument,
  id: string,
  point: readonly [number, number],
  patch: Readonly<Record<string, unknown>>,
  mergeKey?: string,
): Replace | null {
  const before = items(document, [id])
  const item = before[0]
  if (!item || item.geometry.type !== 'Point') return null
  const properties: Record<string, unknown> = { ...item.properties }
  for (const [key, value] of Object.entries(patch)) {
    if (key === 'id' || key === 'layer') continue
    if (value === undefined) delete properties[key]
    else properties[key] = value
  }
  const after = {
    ...item,
    geometry: { type: 'Point' as const, coordinates: [point[0], point[1]] as [number, number] },
    properties: properties as SketchProperties,
  }
  return new Replace('Place', before, [after], mergeKey)
}

/** Merge `patch` into the properties; `undefined` removes a key. `layer` and `id` stay. */
export function setProperties(
  document: EditorDocument,
  ids: readonly string[],
  patch: Readonly<Record<string, unknown>>,
  mergeKey?: string,
): Replace | null {
  const before = items(document, ids)
  if (!before.length) return null
  const after = before.map((item) => {
    const properties: Record<string, unknown> = { ...item.properties }
    for (const [key, value] of Object.entries(patch)) {
      if (key === 'id') continue
      if (value === undefined) delete properties[key]
      else properties[key] = value
    }
    return { ...item, properties: properties as SketchProperties }
  })
  return new Replace('Edit properties', before, after, mergeKey)
}

export function normalizeDegrees(degrees: number): number {
  const value = ((degrees % 360) + 360) % 360
  return Math.round(value * 1e6) / 1e6
}

// --- history ---------------------------------------------------------------------------------

/** What changed the history: a step done, undone, redone or amended, or a save. */
export type HistoryCause = 'execute' | 'undo' | 'redo' | 'amend' | 'save'

export interface HistoryEvents extends Record<string, unknown> {
  change: { canUndo: boolean; canRedo: boolean; dirty: boolean; cause: HistoryCause }
}

export class History {
  private readonly done: { command: Command; state: number }[] = []
  private readonly undone: { command: Command; state: number }[] = []
  private readonly events = new Emitter<HistoryEvents>()
  private sealed = true
  private states = 0
  private saved = 0
  /** Increases with every change of the document (to trigger autosaves). */
  version = 0
  /** Nothing is done, undone or redone while it is set: someone's agent is at work on the
   * draft (ADR-0071). */
  locked = false

  constructor(
    readonly document: EditorDocument,
    readonly limit = 200,
  ) {}

  get canUndo(): boolean {
    return this.done.length > 0
  }

  get canRedo(): boolean {
    return this.undone.length > 0
  }

  /** Whether the document differs from the last saved state (undo can make it clean again). */
  get dirty(): boolean {
    return this.current !== this.saved
  }

  /** Labels of what undo would revert, most recent first. */
  get undoLabels(): string[] {
    return this.done.map((d) => d.command.label).reverse()
  }

  /** Apply and record a command; `null` (nothing to do) is ignored. */
  execute(command: Command | null): boolean {
    if (!command || this.locked) return false
    this.document.batch(() => command.apply(this.document))
    const last = this.done[this.done.length - 1]
    const state = ++this.states
    if (
      !this.sealed &&
      command.mergeKey !== undefined &&
      last?.command instanceof Replace &&
      command instanceof Replace &&
      last.command.mergeKey === command.mergeKey
    ) {
      this.done[this.done.length - 1] = { command: last.command.followedBy(command), state }
    } else {
      this.done.push({ command, state })
      if (this.done.length > this.limit) this.done.shift()
    }
    this.sealed = command.mergeKey === undefined
    this.undone.length = 0
    this.changed('execute')
    return true
  }

  /**
   * Fold `command` into the last step, applied after it and undone with it: what the
   * editor works out from that step (a building's rooms from its walls, ADR-0062). Only
   * while the last step is still the one in `state` and nothing merges into it any more
   * (the drag was released); `false` otherwise, and nothing is applied.
   */
  amend(command: Command, state: number): boolean {
    if (this.locked) return false
    const last = this.done[this.done.length - 1]
    if (!last || last.state !== state || !this.sealed) return false
    this.document.batch(() => command.apply(this.document))
    const both = new Batch(last.command.label, [last.command, command])
    this.done[this.done.length - 1] = { command: both, state: ++this.states }
    this.changed('amend')
    return true
  }

  /** Whether a drag is still merging its steps into the last one. */
  get merging(): boolean {
    return !this.sealed
  }

  /** End the current merge (the drag was released): the next command starts a new entry. */
  seal(): void {
    this.sealed = true
  }

  /**
   * A drag given up (Escape): its step, still merging under `mergeKey`, reverted and
   * dropped, with nothing to redo. `false` when the last step is not that drag's.
   */
  discard(mergeKey: string): boolean {
    const last = this.done[this.done.length - 1]
    if (this.sealed || !last || last.command.mergeKey !== mergeKey) return false
    this.done.pop()
    this.document.batch(() => last.command.revert(this.document))
    this.sealed = true
    this.changed('undo')
    return true
  }

  undo(): boolean {
    if (this.locked) return false
    const entry = this.done.pop()
    if (!entry) return false
    this.document.batch(() => entry.command.revert(this.document))
    this.undone.push(entry)
    this.sealed = true
    this.changed('undo')
    return true
  }

  redo(): boolean {
    if (this.locked) return false
    const entry = this.undone.pop()
    if (!entry) return false
    this.document.batch(() => entry.command.apply(this.document))
    this.done.push(entry)
    this.sealed = true
    this.changed('redo')
    return true
  }

  /** Identifies the document's state now (what a save takes a snapshot of). */
  get state(): number {
    return this.current
  }

  /**
   * The document as it was in `state` is what is saved now (by default, as it
   * is). After a save that ran while the user kept editing, or undid, the
   * snapshot's state is marked: if the document differs from it, it is dirty.
   */
  markSaved(state: number = this.current): void {
    this.saved = state
    this.emit('save')
  }

  on<K extends keyof HistoryEvents>(
    event: K,
    listener: (payload: HistoryEvents[K]) => void,
  ): () => void {
    return this.events.on(event, listener)
  }

  private get current(): number {
    return this.done[this.done.length - 1]?.state ?? 0
  }

  private changed(cause: HistoryCause): void {
    this.version++
    this.emit(cause)
  }

  private emit(cause: HistoryCause): void {
    this.events.emit('change', {
      canUndo: this.canUndo,
      canRedo: this.canRedo,
      dirty: this.dirty,
      cause,
    })
  }
}
