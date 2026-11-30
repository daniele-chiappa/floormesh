/**
 * The Wall tool's bar (ADR-0062), as this browser last left it: thickness, side, height and
 * whether the thickness stays all along. The first time: up to the floor above.
 */

import { DEFAULT_WALL, type WallSettings } from '@floormesh/engine/editor'

const KEY = 'floormesh.editor.wall'
const SIDES = ['inside', 'centre', 'outside'] as const

/** The settings kept, or the defaults for what is missing or wrong. */
export function rememberedWall(): WallSettings {
  try {
    const kept = JSON.parse(localStorage.getItem(KEY) ?? 'null') as Partial<WallSettings> | null
    return wallSettingsOf(kept ?? {})
  } catch {
    return { ...DEFAULT_WALL }
  }
}

export function rememberWall(settings: WallSettings): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(settings))
  } catch {
    // Storage refused: the bar keeps them as long as the page.
  }
}

export function wallSettingsOf(given: Partial<Record<keyof WallSettings, unknown>>): WallSettings {
  const thickness = Number(given.thickness)
  const height = given.height === 'storey' ? 'storey' : Number(given.height)
  return {
    thickness: thickness > 0 && thickness <= 5 ? thickness : DEFAULT_WALL.thickness,
    side: SIDES.includes(given.side as never)
      ? (given.side as WallSettings['side'])
      : DEFAULT_WALL.side,
    height: height === 'storey' || (height > 0 && height <= 100) ? height : DEFAULT_WALL.height,
    sameThickness:
      typeof given.sameThickness === 'boolean' ? given.sameThickness : DEFAULT_WALL.sameThickness,
    type:
      given.type === null || typeof given.type === 'string'
        ? (given.type as string | null)
        : (DEFAULT_WALL.type ?? null),
  }
}
