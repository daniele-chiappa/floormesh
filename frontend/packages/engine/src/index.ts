/**
 * FloorMesh scene engine: framework-free, see `README.md`.
 */

export {
  Engine,
  type Backend,
  type EngineEvents,
  type EngineInput,
  type EngineOptions,
  type InputHandler,
} from './floormesh/engine'
export { ViewState, type Viewport } from './core/camera'
export { DEFAULT_FOV, type Camera3D } from './core/camera3d'
export { siteToWorld, worldToSite, type SitePoint } from './core/coords'
export type { FloorDisplay } from './core/floors'
export { enableDragging, type DraggingOptions, type EntityMoveRequest } from './floormesh/dragging'
export { slotOf, slotProblems, type SlotUse } from './floormesh/containers'
export { EntityModel, type EntityChanges } from './floormesh/entities'
export {
  COLOUR_MAPS,
  colourAt,
  fractionOf,
  heatmapValue,
  scaleOf,
  valueAt,
  type HeatmapScale,
} from './floormesh/heatmap'
export { layerVisible } from './floormesh/layers'
export { ENGLISH as ENGINE_ENGLISH, setEngineTexts, type EngineTexts } from './floormesh/texts'
export {
  cellOf,
  cellsHolding,
  columnOccupancy,
  OCCUPANCY_COLORS,
  type LocationCell,
  type LocationMark,
  type Occupancy,
  type OccupancyOf,
} from './floormesh/location-layer'
export { MotionBuffer, type Pose } from './core/motion'
export {
  ReplaySource,
  SPEEDS,
  type FetchChunk,
  type ReplayListener,
  type ReplayState,
  type ReplayTarget,
} from './floormesh/replay'
export {
  createPrimitiveRenderer,
  type PrimitiveRenderer,
  type RenderMode,
} from './floormesh/primitives'
export { iconSvg, iconUrl } from './floormesh/thumbnails'
export { DEFAULT_WALLS, type WallMode, type WallView } from './floormesh/walls3d'
export { WidgetLibrary, type WidgetMesh } from './floormesh/widgets'
