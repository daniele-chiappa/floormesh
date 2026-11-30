/** What the editor overlay shows, independent of how it is drawn. */

import type { Pt } from '../../core/editor/geometry'
import type { SnapKind } from './snap'

export type LineStyle =
  | 'selection'
  | 'hover'
  | 'ghost'
  | 'guide'
  | 'box'
  | 'drawing'
  /** What a revision of the draft touched (ADR-0071): drawn bright, then faded. */
  | 'touched'
  /** Where what it took away was. */
  | 'gone'

export interface OverlayLine {
  points: Pt[]
  closed: boolean
  style: LineStyle
}

export interface OverlayHandle {
  point: Pt
  kind: 'vertex' | 'midpoint' | 'rotate'
}

export interface OverlayLabel {
  at: Pt
  text: string
  /** A wall's segment's length: a click on it asks for another (ADR-0062). */
  dimension?: { item: string; segment: number }
  /** Something wrong, written in red: stairs too steep. */
  warning?: boolean
}

export interface OverlayModel {
  lines: OverlayLine[]
  handles: OverlayHandle[]
  labels: OverlayLabel[]
  snap: { point: Pt; kind: SnapKind } | null
}

export function emptyOverlay(): OverlayModel {
  return { lines: [], handles: [], labels: [], snap: null }
}
