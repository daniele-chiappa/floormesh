/**
 * How walls are drawn in 3D (iteration 19): the buttons of a live map's toolbar and of the
 * editor's, and the way this browser last chose.
 */
import type { WallMode } from '@floormesh/engine'
import { i18n } from '@/i18n'

export const WALL_MODES: readonly WallMode[] = ['high', 'cut', 'low']

/** A way of drawing walls, as its button names it: the editor's words (`editorBar.walls`). */
export function wallName(mode: WallMode): string {
  return i18n.global.t(`editorBar.walls.${mode}.name`)
}

/** What a way of drawing walls does, for its button's title. */
export function wallTitle(mode: WallMode): string {
  return i18n.global.t(`editorBar.walls.${mode}.title`)
}

/** The way this browser last chose under `key`, else `fallback`. */
export function rememberedWalls(key: string, fallback: WallMode): WallMode {
  try {
    const kept = localStorage.getItem(key)
    return WALL_MODES.find((mode) => mode === kept) ?? fallback
  } catch {
    return fallback // storage refused (a private window)
  }
}

/** Keep the way chosen under `key`. */
export function rememberWalls(key: string, mode: WallMode): void {
  try {
    localStorage.setItem(key, mode)
  } catch {
    // Storage refused (a private window): the choice lasts as long as the page.
  }
}
