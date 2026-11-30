/**
 * A building's rooms kept up to date as its walls change (ADR-0062).
 *
 * After each step that touches walls, room separations or a building, the buildings it
 * concerns are worked out again by the backend (`POST …/rooms`, which joins the walls as
 * the build does), and their rooms and floor are folded into that step: one undo takes the
 * walls and their rooms back together. An answer that comes after the walls changed again
 * is asked again; one that comes after other steps is a step of its own.
 */

import type { RoomsResult, SketchFeature } from '@floormesh/contracts'
import type { Rect } from '../../core/editor/geometry'
import { curvedGeometry } from './arcs'
import {
  Add,
  Batch,
  Remove,
  Replace,
  type Command,
  type History,
  type HistoryCause,
} from './commands'
import type { EditorItem } from './document'
import { allPoints } from './shapes'

/** A building's rooms, worked out from the features that bound them. */
export type AskRooms = (building: string, features: SketchFeature[]) => Promise<RoomsResult>

export interface RoomsOptions {
  /** Milliseconds of quiet after a change before its buildings are asked again. */
  delay?: number
  /** Told when the backend could not work the rooms out. */
  failed?: (error: unknown) => void
}

export const ROOMS_DELAY = 400
/** Metres around a building in which other walls and separations may part its rooms. */
const REACH = 1
const LABEL = 'Rooms'

export class RoomsUpkeep {
  /** The document's items, as they were before the step now being done. */
  private readonly known = new Map<string, EditorItem>()
  /** What the step being done touched, as it was before. */
  private readonly touched = new Map<string, EditorItem | undefined>()
  private readonly pending = new Set<string>()
  private timer: ReturnType<typeof setTimeout> | null = null
  private asking = false
  private applying = false
  private disposed = false
  /** Increases at each undo and redo: answers asked before are given up. */
  private generation = 0
  private readonly cleanups: (() => void)[]

  constructor(
    private readonly history: History,
    private readonly ask: AskRooms,
    private readonly options: RoomsOptions = {},
  ) {
    const document = history.document
    for (const id of document.ids()) this.known.set(id, document.get(id)!)
    this.cleanups = [
      document.on('change', ({ ids }) => {
        for (const id of ids) {
          if (!this.touched.has(id)) this.touched.set(id, this.known.get(id))
          const item = document.get(id)
          if (item) this.known.set(id, item)
          else this.known.delete(id)
        }
      }),
      history.on('change', ({ cause }) => this.changed(cause)),
    ]
  }

  /** Whether buildings are waiting to be worked out, or one is being. */
  get busy(): boolean {
    return this.asking || this.pending.size > 0
  }

  dispose(): void {
    this.disposed = true
    if (this.timer !== null) clearTimeout(this.timer)
    this.timer = null
    this.pending.clear()
    for (const cleanup of this.cleanups) cleanup()
  }

  private changed(cause: HistoryCause): void {
    const touched = [...this.touched]
    this.touched.clear()
    if (cause === 'undo' || cause === 'redo') {
      // The step goes, or comes back, with the rooms worked out of it.
      this.generation++
      this.pending.clear()
      return
    }
    if (cause !== 'execute' || this.applying) return
    for (const building of this.concerned(touched)) this.pending.add(building)
    if (this.pending.size) this.schedule()
  }

  /** The buildings whose rooms what was touched may change, as it was and as it is. */
  private concerned(touched: [string, EditorItem | undefined][]): Set<string> {
    const found = new Set<string>()
    let boxes: Map<string, Rect> | null = null
    for (const [id, before] of touched) {
      for (const item of [before, this.known.get(id)]) {
        const p = item?.properties
        if (!item || !p) continue
        if (p.generator === 'building') found.add(item.id)
        if (p.generator !== 'wall' && p.generator !== 'separation') continue
        if (typeof p.building === 'string' && p.building) found.add(p.building)
        boxes ??= this.buildingBoxes()
        const box = boxOf(item)
        for (const [building, around] of boxes) if (overlaps(box, around)) found.add(building)
      }
    }
    return found
  }

  /** Each building's bounds and its walls', and some way around them. */
  private buildingBoxes(): Map<string, Rect> {
    const boxes = new Map<string, Rect>()
    for (const item of this.known.values())
      if (item.properties.generator === 'building') boxes.set(item.id, boxOf(item))
    for (const item of this.known.values()) {
      const building = item.properties.building
      if (item.properties.generator !== 'wall' || typeof building !== 'string') continue
      const box = boxes.get(building)
      if (box) boxes.set(building, union(box, boxOf(item)))
    }
    for (const [building, box] of boxes) boxes.set(building, grown(box, REACH))
    return boxes
  }

  private schedule(): void {
    if (this.disposed) return
    if (this.timer !== null) clearTimeout(this.timer)
    this.timer = setTimeout(() => {
      this.timer = null
      void this.flush()
    }, this.options.delay ?? ROOMS_DELAY)
  }

  /** Work the pending buildings out, one at a time, once no drag is going on. */
  private async flush(): Promise<void> {
    if (this.asking) return // the one asking goes on with the others
    this.asking = true
    try {
      while (this.pending.size && !this.disposed) {
        if (this.history.merging) return this.schedule()
        const building = this.pending.values().next().value!
        this.pending.delete(building)
        await this.update(building)
      }
    } finally {
      this.asking = false
    }
  }

  private async update(building: string): Promise<void> {
    if (this.history.document.get(building)?.properties.generator !== 'building') return
    const inputs = this.inputs(building)
    const generation = this.generation
    const state = this.history.state
    let answer: RoomsResult
    try {
      answer = await this.ask(building, inputs.map(featureOf))
    } catch (error) {
      if (!this.disposed) this.options.failed?.(error)
      return
    }
    if (this.disposed || generation !== this.generation) return
    const now = this.inputs(building)
    if (
      this.history.merging ||
      now.length !== inputs.length ||
      now.some((x, i) => x !== inputs[i])
    ) {
      this.pending.add(building) // its walls changed again, or are being dragged
      return
    }
    const command = this.commandOf(answer, inputs)
    if (!command) return
    this.applying = true
    try {
      if (!this.history.amend(command, state)) this.history.execute(command)
    } finally {
      this.applying = false
    }
  }

  /** What bounds a building's rooms: the building, its rooms, its walls, and the walls and
   * separations of others about it. */
  private inputs(building: string): EditorItem[] {
    const document = this.history.document
    const around = this.buildingBoxes().get(building)
    return document.ids().flatMap((id) => {
      const item = document.get(id)!
      const p = item.properties
      const wanted =
        id === building ||
        (p.generator === 'zone' && p.type === 'room' && p.building === building) ||
        ((p.generator === 'wall' || p.generator === 'separation') &&
          (p.building === building || (around !== undefined && overlaps(boxOf(item), around))))
      return wanted ? [item] : []
    })
  }

  /** The answer as one edit of the document, or `null` when it changes nothing. */
  private commandOf(answer: RoomsResult, inputs: readonly EditorItem[]): Command | null {
    const document = this.history.document
    const own = new Set(inputs.map((item) => item.id))
    const before: EditorItem[] = []
    const after: EditorItem[] = []
    const added: EditorItem[] = []
    const taken = new Set<string>()
    for (const feature of [...answer.rooms, ...(answer.building ? [answer.building] : [])]) {
      let id = String(feature.properties.id)
      const old = own.has(id) ? document.get(id) : undefined
      if (!old && document.get(id)) id = document.newId(id, taken) // another's id
      const item: EditorItem = {
        id,
        geometry: feature.geometry,
        properties: { ...feature.properties, id },
      }
      if (!old) {
        added.push(item)
        taken.add(id)
      } else if (!same(old, item)) {
        before.push(old)
        after.push(item)
      }
    }
    const steps: Command[] = []
    const gone = answer.removed.filter((id) => own.has(id) && document.get(id))
    if (gone.length) steps.push(new Remove(gone))
    if (after.length) steps.push(new Replace(LABEL, before, after))
    if (added.length) steps.push(new Add(added, LABEL))
    if (!steps.length) return null
    return steps.length === 1 ? steps[0]! : new Batch(LABEL, steps)
  }
}

function featureOf(item: EditorItem): SketchFeature {
  return {
    type: 'Feature',
    geometry: item.geometry,
    properties: { ...item.properties, id: item.id },
  }
}

/** The same geometry and properties, whatever the order of their keys. */
function same(a: EditorItem, b: EditorItem): boolean {
  return stable(a.geometry) === stable(b.geometry) && stable(a.properties) === stable(b.properties)
}

function stable(value: unknown): string {
  return JSON.stringify(value, (_key, v: unknown) =>
    v && typeof v === 'object' && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v).sort(([x], [y]) => (x < y ? -1 : x > y ? 1 : 0)))
      : v,
  )
}

function boxOf(item: EditorItem): Rect {
  const box = { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity }
  for (const [x, y] of allPoints(curvedGeometry(item))) {
    box.minX = Math.min(box.minX, x)
    box.minY = Math.min(box.minY, y)
    box.maxX = Math.max(box.maxX, x)
    box.maxY = Math.max(box.maxY, y)
  }
  return box
}

function union(a: Rect, b: Rect): Rect {
  return {
    minX: Math.min(a.minX, b.minX),
    minY: Math.min(a.minY, b.minY),
    maxX: Math.max(a.maxX, b.maxX),
    maxY: Math.max(a.maxY, b.maxY),
  }
}

function grown(box: Rect, by: number): Rect {
  return { minX: box.minX - by, minY: box.minY - by, maxX: box.maxX + by, maxY: box.maxY + by }
}

function overlaps(a: Rect, b: Rect): boolean {
  return a.minX <= b.maxX && b.minX <= a.maxX && a.minY <= b.maxY && b.minY <= a.maxY
}
