/**
 * The map editor's core, without rendering or UI: a document of items,
 * reversible commands with undo/redo, hit-testing, snapping and measures.
 * Hosts drive it from pointer and keyboard input (ADR-0016).
 */

export * as commands from './commands'
export { connectEditor } from './connect'
export { EditorController, MAX_DIMENSIONS, type EditorOptions, type KeyInput } from './controller'
export { EditorOverlay } from './overlay'
export type { OverlayModel, OverlayLine, OverlayHandle, OverlayLabel } from './overlay-model'
export { rectangle, type DrawKind, type ToolInput, type ToolName } from './tools'
export { History, Replace, Add, Remove, Batch, type Command, type HistoryCause } from './commands'
export { RoomsUpkeep, ROOMS_DELAY, type AskRooms, type RoomsOptions } from './rooms'
export { buildingCentre, buildingGroup, buildingOf, moveBuilding } from './buildings'
export {
  hostedBy,
  hostedOn,
  isOpening,
  OPENING_GENERATORS,
  standardWidth,
  STANDARD_WIDTHS,
  type OpeningGenerator,
} from './hosting'
export { DEFAULT_OPENING, type OpeningSettings } from './opening-tool'
export {
  DOUBLE_MAXIMUM,
  DOUBLE_MINIMUM,
  doubleLineWalls,
  type DoubleLineOptions,
  type DoubleLines,
} from './double-lines'
export { labelPoint, LABEL_PRECISION } from './labels'
export * as arrange from './arrange'
export type { RackRowOptions, SeriesOptions } from './arrange'
export { SketchModel, idPrefix, type EditorDocument, type EditorItem } from './document'
export * as geometry from '../../core/editor/geometry'
export type { Pt, Rect } from '../../core/editor/geometry'
export {
  hitItem,
  hitVertex,
  itemsInRect,
  type HitOptions,
  type ItemHit,
  type ItemSource,
} from './hittest'
export { measure, formatArea, formatAngle, formatLength, type Measures } from './measure'
export { convertToSketch, referenceItems, referenceSource, type ReferenceItem } from './reference'
export {
  convertTo,
  sidesOf,
  targetsOf,
  type ConvertOptions,
  type ConvertTarget,
  type StairsShape,
  type WallSide,
} from './convert'
export { primitivesOf, riseOf, sketchPrimitives, sketchScene, storeyHeight } from './preview'
export type { PreviewOptions } from './preview'
export { Selection } from '../../core/editor/selection'
export * as shapes from './shapes'
export {
  DEFAULT_SNAP,
  Snapper,
  roundTo,
  type Guide,
  type ReferenceShape,
  type SnapKind,
  type SnapOptions,
  type SnapResult,
} from './snap'
export { DEFAULT_WALL, WallTool } from './wall-tool'
export { DEFAULT_STAIRS, percent, RAMP_WIDTH, StairsTool } from './stairs-tool'
export { doorSide, doorsOf, doorsText, servesOf, sideMarks } from './shafts'
export type { StairsDrawn, StairsSettings } from './stairs-tool'
export type { WallPrompt, WallSettings, WallSideChoice } from './wall-tool'
export { joins } from './preview'
export { isWall, segmentsOf, setSegmentLength, wallDimensions } from './dimensions'
export { attachedTo, cutWall, insideFace, makeBuilding, withFollowers } from './network'
export { arcCut, bulgesOf, curvedGeometry } from './arcs'
export { heightsOf, keptHeights, segmentCount, type SegmentHeights } from './heights'
