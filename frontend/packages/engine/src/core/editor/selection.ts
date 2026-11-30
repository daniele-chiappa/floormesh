/** The selected items, in selection order. */

import { Emitter } from '../events'

export interface SelectionEvents extends Record<string, unknown> {
  change: { ids: readonly string[] }
}

export class Selection {
  private selected: string[] = []
  private readonly events = new Emitter<SelectionEvents>()

  get ids(): readonly string[] {
    return this.selected
  }

  get size(): number {
    return this.selected.length
  }

  has(id: string): boolean {
    return this.selected.includes(id)
  }

  set(ids: Iterable<string>): void {
    const next = [...new Set(ids)]
    if (next.length === this.selected.length && next.every((id, i) => id === this.selected[i]))
      return
    this.selected = next
    this.events.emit('change', { ids: this.selected })
  }

  /** Shift-click: add or remove one item. */
  toggle(id: string): void {
    this.set(this.has(id) ? this.selected.filter((s) => s !== id) : [...this.selected, id])
  }

  add(ids: Iterable<string>): void {
    this.set([...this.selected, ...ids])
  }

  clear(): void {
    this.set([])
  }

  /** Forget ids that no longer exist (after undo, delete). */
  retain(exists: (id: string) => boolean): void {
    this.set(this.selected.filter(exists))
  }

  on<K extends keyof SelectionEvents>(
    event: K,
    listener: (payload: SelectionEvents[K]) => void,
  ): () => void {
    return this.events.on(event, listener)
  }
}
