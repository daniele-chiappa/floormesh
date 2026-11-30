/**
 * Which way a map is turned when it knows its north (ADR-0059): drawing up or north up,
 * kept in this browser for each view, share or map edited; and where north points on the
 * screen, for the compass.
 */

import { ref, type Ref } from 'vue'

import type { Engine } from '@floormesh/engine'

export type Orientation = 'drawing' | 'north'

export function useOrientation(engine: Readonly<Ref<Engine | undefined>>, key: () => string) {
  const orientation = ref<Orientation>('drawing')
  /** Radians counter-clockwise from up; `null` while the map's north is unknown. */
  const northOnScreen = ref<number | null>(null)

  function orient(next: Orientation, remember = true): void {
    const current = engine.value
    orientation.value = next
    current?.turn(next === 'north' && current.north !== null ? -current.north : 0)
    if (!remember) return
    try {
      localStorage.setItem(key(), next)
    } catch {
      // Storage refused (a private window): the choice lasts as long as the page.
    }
  }

  /** The way this browser last turned it. */
  function remembered(): Orientation {
    try {
      return localStorage.getItem(key()) === 'north' ? 'north' : 'drawing'
    } catch {
      return 'drawing'
    }
  }

  /** The compass follows the view (call it on each frame), only when it really turned. */
  function follow(): void {
    const now = engine.value?.northOnScreen() ?? null
    const was = northOnScreen.value
    if (now === null ? was !== null : was === null || Math.abs(now - was) > 0.002) {
      northOnScreen.value = now
    }
  }

  return { orientation, northOnScreen, orient, remembered, follow }
}
