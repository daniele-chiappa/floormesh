/**
 * The storage locations' state a view's live connection gives (ADR-0040): a snapshot of
 * the view's floors, then the states that changed and those cleared. Codes are unique
 * within a map only, so states are kept by map and code.
 */

import type { LiveLocationState, WsMessage } from '@floormesh/contracts'

export const locationKey = (map: string, code: string) => `${map}\u0000${code}`

export class LocationBook {
  private readonly states = new Map<string, LiveLocationState>()

  /** Take a message in; whether the states changed. */
  apply(message: WsMessage): boolean {
    if (message.type === 'snapshot') {
      this.states.clear()
      for (const state of message.locations ?? [])
        this.states.set(locationKey(state.map, state.code), state)
      return true
    }
    if (message.type !== 'locations') return false
    for (const gone of message.cleared) this.states.delete(locationKey(gone.map, gone.code))
    for (const state of message.states) this.states.set(locationKey(state.map, state.code), state)
    return message.states.length > 0 || message.cleared.length > 0
  }

  get(map: string, code: string): LiveLocationState | undefined {
    return this.states.get(locationKey(map, code))
  }

  get size(): number {
    return this.states.size
  }

  list(): LiveLocationState[] {
    return [...this.states.values()]
  }
}
