/** Stacking in 2D, where nothing is depth-tested: Three.js `renderOrder` values. */

/** `renderOrder` step per `draw_order`, leaving room for a fill and its outline. */
export const ORDER_STEP = 10
/** Everything the engine draws above the floor plan starts here. */
export const ENTITY_ORDER = 100_000
