/**
 * Plug an `EditorController` into an `Engine`: pointer input goes to the
 * editor (middle button and empty-space drags with Space still pan), and the
 * overlay is drawn above the scene and kept in step with the zoom.
 *
 * In 3D (ADR-0020) the pointer lands on the floor plane, the tools get what
 * the ray hits first, drags from empty space orbit the camera, and the
 * selection's vertical handles (heights, bases, levels) are dragged along a
 * vertical plane facing the camera. A selected wall's face under the pointer
 * lights up (iteration 19): its top, its left or right face, an end. Pulled,
 * its top sets the segment's height (Shift: the wall's), a side moves the
 * segment (Alt: the wall's thickness), an end draws the wall out or back;
 * caught by what is near (Alt for a top, Shift for the others: free), or typed
 * and Enter; Escape gives it up. Ctrl drags the whole wall, as in 2D. The walls
 * selected stand whole, and with the Opening tool the wall under the pointer
 * and the one the opening would go on; an opening's head and sill are dragged
 * by handles, caught by its wall's top and the other openings on it.
 */

import type { Engine, EngineInput, SceneHit } from '../engine'
import { chordsOf, segmentAlong } from './arcs'
import { Replace, setProperties } from './commands'
import type { EditorController } from './controller'
import { PullOverlay, VerticalHandleOverlay } from './handles3d'
import { EditorOverlay } from './overlay'
import type { ToolInput } from './tools'
import type { EditorItem } from './document'
import { withFollowers } from './network'
import { PULL_MIN, pulledTop, steppedHeight, topCatches, wallBase } from './pull'
import {
  endCatches,
  endFrame,
  endNear,
  extendedEnd,
  faceCatches,
  movedSegment,
  segmentFrame,
  SIDE_STEP,
  thickened,
  THICKNESS_STEP,
} from './sides'
import type { Pt } from '../../core/editor/geometry'
import { heightsOf } from './heights'
import { isOpening } from './hosting'
import {
  heightOnRay,
  openingCatches,
  valueAt,
  verticalHandles,
  type VerticalHandle,
} from './vertical'
import { texts } from '../texts'

/** Pixels from a handle within which a press takes it. */
const HANDLE_PX = 12

/** Pixels on the screen within which a pulled face is caught by what is near. */
const CATCH_PX = 10

export function connectEditor(engine: Engine, controller: EditorController): () => void {
  const overlay = new EditorOverlay(globalThis.document, (label) => {
    if (label.dimension) controller.askDimension(label.dimension.item, label.dimension.segment)
  })
  const handles = new VerticalHandleOverlay()
  const pulled = new PullOverlay()
  engine.addOverlay(overlay.group)
  engine.addOverlay(handles.group)
  engine.addOverlay(pulled.group)
  let scale = engine.pixelScale()
  let shown: VerticalHandle[] = []
  let dragging: { handle: VerticalHandle; merge: string } | null = null
  let drags = 0

  const toTool = (input: EngineInput): ToolInput => {
    const tool: ToolInput = {
      point: [input.site.x, input.site.y],
      shift: input.shift,
      alt: input.alt,
      mod: input.mod,
      time: input.time,
    }
    if (engine.renderMode === '3d') {
      const hit = (lastHit = engine.raycastScene(input.screen.x, input.screen.y))
      // A run of a wall is the wall (`<id>:r2`...); anything else, the primitive hit.
      const id = hit ? (hit.wall?.wall ?? hit.id) : null
      tool.hit = id
      tool.hitPoint = hit?.point ?? null
      tool.orbit = true
      // The surface under what is being moved (the selection aside), for fixtures on walls.
      const selected = new Set(controller.selection.ids)
      const under =
        id && selected.has(id) ? engine.raycastScene(input.screen.x, input.screen.y, selected) : hit
      tool.surface = under ? { point: under.point, normal: under.normal } : null
    }
    return tool
  }

  /** The face lit up: of a selected wall under the pointer, with the Select tool. */
  let lastHit: SceneHit | null = null
  let lit: string | null = null
  const lightFace = (hit: SceneHit | null): void => {
    const on = hit?.wall
    const item =
      on && controller.tool === 'select' && controller.selection.has(on.wall)
        ? controller.document.get(on.wall)
        : undefined
    const segment = item && on ? segmentAlong(item, on.along) : null
    if (!item || !on || segment === null) {
      lit = null
      engine.showFace(null)
      return
    }
    lit = item.id
    engine.showFace({ wall: item.id, face: on.face, lines: chordsOf(item)[segment]! })
  }

  /** The walls standing whole in 3D: those selected, with the Opening tool the wall under
   * the pointer and the one the opening would go on (iteration 19). */
  let whole: string | null = null
  const keepWhole = (): void => {
    const ids = new Set(controller.selection.ids)
    if (controller.tool === 'opening') {
      for (const id of [lastHit?.wall?.wall, controller.openingWall]) if (id) ids.add(id)
    }
    const key = [...ids].sort().join('\n')
    if (key === whole) return
    whole = key
    engine.setWalls({ whole: ids })
  }

  /** The top of a wall's segment, metres above the floor (iteration 19). */
  const segmentTop = (wall: EditorItem, segment: number): number =>
    wallBase(wall) + (heightsOf(wall)?.[segment] ?? controller.builtWall(wall).height)

  const refreshHandles = (): void => {
    const ids = controller.selection.ids
    const item = ids.length === 1 ? controller.document.get(ids[0]!) : undefined
    const built = item?.properties.generator === 'wall' ? controller.builtWall(item) : undefined
    shown = engine.renderMode === '3d' && item ? verticalHandles(item, built) : []
    if (item && isOpening(item)) {
      // An opening's head and sill caught by its wall's top and the openings on it.
      const { heads, sills, max } = openingCatches(controller.document, item, segmentTop)
      shown = shown.map((h) => ({
        ...h,
        catches: h.property === 'sill' ? sills : heads,
        ...(max !== null ? { max } : {}),
      }))
    }
    handles.update(shown, engine.floorHeight(), 10 / scale, dragging?.handle)
  }

  const handleAt = (x: number, y: number): VerticalHandle | null => {
    let best: VerticalHandle | null = null
    let bestDistance = HANDLE_PX
    for (const handle of shown) {
      const at = engine.screenOf(...handle.at)
      const distance = Math.hypot(at.x - x, at.y - y)
      if (distance <= bestDistance) [best, bestDistance] = [handle, distance]
    }
    return best
  }

  const drag = (input: EngineInput): void => {
    if (!dragging) return
    const ray = engine.pointerRay(input.screen.x, input.screen.y)
    const [x, y] = dragging.handle.at
    const height = ray ? heightOnRay(ray, [x, y]) : null
    if (height === null) return
    const handle = dragging.handle
    // Caught by a height within a few pixels (an opening's), unless Alt.
    let caught: number | null = null
    if (handle.catches?.length && !input.alt && controller.snapping) {
      let best = CATCH_PX
      for (const c of handle.catches) {
        const d = Math.abs(engine.screenOf(x, y, c).y - input.screen.y)
        if (d <= best) [caught, best] = [c, d]
      }
    }
    let value = valueAt(handle, height - engine.floorHeight())
    if (caught !== null && handle.property === 'height') value = Math.max(0.1, caught - handle.from)
    if (caught !== null && handle.property === 'sill')
      value = Math.max(0, Math.min(caught, (handle.keep ?? caught) - 0.05))
    // Never above its wall's top: a head's height is from its sill.
    if (handle.max !== undefined)
      value = Math.min(value, handle.max - (handle.property === 'height' ? handle.from : 0))
    value = Math.round(value * 1000) / 1000
    const patch: Record<string, unknown> = { [handle.property]: value, ...handle.patch }
    // A sill leaves the head where it was: the opening's height is what is between.
    if (handle.property === 'sill' && handle.keep !== undefined)
      patch.height = Math.round((handle.keep - value) * 1000) / 1000
    const command = setProperties(controller.document, [handle.id], patch, dragging.merge)
    if (command) controller.history.execute(command)
  }

  /**
   * A selected wall's face being pulled (iteration 19): its top up or down (a segment's
   * height, `whole` the wall's), a side out or in (the segment moved, or with Alt the wall
   * thicker or thinner), an end out or back (the wall longer or shorter).
   */
  let pulling: {
    kind: 'top' | 'side' | 'thickness' | 'end'
    wall: string
    segment: number
    whole: boolean
    face: 'left' | 'right' | null
    end: 'start' | 'end' | null
    /** Where it was taken: in plan, and metres above the floor. */
    anchor: Pt
    at: number
    /** The way out of the face, in plan (a side's or an end's). */
    out: Pt
    /** The wall as it was: each move is worked out from it. */
    original: EditorItem
    merge: string
    /** Where it is caught: a top (metres above the floor), else how far out. */
    catches: { value: number; what: string }[]
    /** A top's height above the wall's base, else how far out it went (metres). */
    amount: number
    caught: { value: number; what: string } | null
    /** A value typed (`2,40`), which holds until Enter. */
    typed: string
  } | null = null

  const startPull = (hit: SceneHit, input: EngineInput): boolean => {
    const on = hit.wall
    if (!on || controller.tool !== 'select' || !controller.selection.has(on.wall)) return false
    const item = controller.document.get(on.wall)
    const segment = item ? segmentAlong(item, on.along) : null
    if (!item || segment === null) return false
    const built = (wall: EditorItem) => controller.builtWall(wall)
    const common = {
      wall: item.id,
      segment,
      anchor: [hit.point[0], hit.point[1]] as Pt,
      at: hit.point[2],
      original: item,
      merge: `pull-${++drags}`,
      caught: null,
      typed: '',
    }
    if (on.face === 'top') {
      pulling = {
        ...common,
        kind: 'top',
        whole: input.shift,
        face: null,
        end: null,
        out: [0, 0],
        catches: topCatches(
          controller.document,
          item,
          segment,
          input.shift,
          built,
          controller.storeyHeight,
        ).map((c) => ({ value: c.top, what: c.what })),
        amount: hit.point[2] - wallBase(item),
      }
    } else if (on.face === 'end') {
      const end = endNear(item, hit.point)
      const frame = end ? endFrame(item, end) : null
      if (!end || !frame) return false
      pulling = {
        ...common,
        kind: 'end',
        whole: false,
        face: null,
        end,
        out: frame.out,
        catches: [
          { value: 0, what: texts().whereItWas() },
          ...endCatches(controller.document, item, end, built).map((value) => ({
            value,
            what: texts().aWall(),
          })),
        ],
        amount: 0,
      }
    } else {
      const frame = segmentFrame(item, segment)
      if (!frame) return true // an arc's side: not pulled
      const face = on.face
      const kind = input.alt ? 'thickness' : 'side'
      const faces = faceCatches(controller.document, item, segment, face, built)
      pulling = {
        ...common,
        kind,
        whole: false,
        face,
        end: null,
        out: face === 'left' ? frame.left : [-frame.left[0], -frame.left[1]],
        // A thickness changes by a centimetre or two: where it was would hold it.
        catches: [
          ...(kind === 'side' ? [{ value: 0, what: texts().whereItWas() }] : []),
          ...faces.map((value) => ({ value, what: texts().aFace() })),
        ],
        amount: 0,
      }
    }
    controller.keyHook = pullKey
    showPull()
    return true
  }

  /** Where the pulled face's label stands, its text, and the guide of what catches it. */
  const showPull = (): void => {
    const pull = pulling
    const item = pull ? controller.document.get(pull.wall) : undefined
    if (!pull || !item) {
      pulled.update(null, 0)
      return
    }
    const caught = pull.caught && !pull.typed ? pull.caught : null
    const metres = (n: number) => texts().number(n, 2)
    let text: string
    if (pull.typed) text = `${pull.typed}▏`
    else if (pull.kind === 'top')
      text = pull.whole
        ? texts().wallTop(metres(pull.amount))
        : texts().segmentTop(pull.segment + 1, metres(pull.amount))
    else if (pull.kind === 'thickness')
      text = texts().thickness(metres(controller.builtWall(pull.original).thickness + pull.amount))
    else if (pull.kind === 'end')
      text = texts().length(metres((endFrame(pull.original, pull.end!)?.length ?? 0) + pull.amount))
    else text = texts().moved(metres(pull.amount))
    if (caught) text += ` · ${caught.what}`
    const out = (p: Pt, by: number): Pt => [p[0] + pull.out[0] * by, p[1] + pull.out[1] * by]
    if (pull.kind === 'top') {
      const chords = pull.whole ? chordsOf(item).flat() : (chordsOf(item)[pull.segment] ?? [])
      pulled.update(
        {
          at: [pull.anchor[0], pull.anchor[1], wallBase(item) + pull.amount],
          text,
          chords,
          guide: caught?.value ?? null,
        },
        engine.floorHeight(),
      )
      return
    }
    // A side's or an end's guide: where the face now stands, along the segment or out of it.
    const frame = pull.kind === 'end' ? null : segmentFrame(pull.original, pull.segment)
    const offsets = controller.builtWall(pull.original).offsets
    const reach = pull.face === 'left' ? offsets[0] : offsets[1]
    const chords: [Pt, Pt][] = frame
      ? [[out(frame.a, reach + pull.amount), out(frame.b, reach + pull.amount)]]
      : [[pull.anchor, out(pull.anchor, pull.amount)]]
    pulled.update(
      {
        at: [...out(pull.anchor, pull.amount), pull.at],
        text,
        chords,
        guide: caught ? pull.at : null,
      },
      engine.floorHeight(),
    )
  }

  /** The pulled face where `amount` says: a top's height above the wall's base, else how
   * far out (metres). */
  const pullTo = (amount: number): void => {
    const pull = pulling
    const item = pull ? controller.document.get(pull.wall) : undefined
    if (!pull || !item) return
    let change: Replace | null = null
    if (pull.kind === 'top') {
      const patch = pulledTop(item, pull.segment, amount, pull.whole, controller.builtWall(item))
      change = setProperties(controller.document, [pull.wall], patch, pull.merge)
    } else {
      const original = pull.original
      let after: EditorItem | null = null
      if (pull.kind === 'side') {
        const offset = pull.face === 'left' ? amount : -amount
        const geometry = movedSegment(original, pull.segment, offset)
        after = geometry ? { ...item, geometry } : null
      } else if (pull.kind === 'thickness') {
        const done = thickened(original, pull.face!, amount, controller.builtWall(original))
        after = done
          ? {
              ...item,
              geometry: done.geometry,
              properties: { ...item.properties, thickness: done.thickness },
            }
          : null
      } else {
        const geometry = extendedEnd(original, pull.end!, amount)
        after = geometry ? { ...item, geometry } : null
      }
      if (!after) return // folded, too thin, too short: it stays where it last was
      const label = pull.kind === 'thickness' ? 'Thickness' : 'Move face'
      change = withFollowers(
        controller.document,
        new Replace(label, [item], [after], pull.merge),
        'across',
      )
    }
    pull.amount = amount
    controller.history.execute(change)
    showPull()
  }

  const movePull = (input: EngineInput): void => {
    const pull = pulling
    const item = pull ? controller.document.get(pull.wall) : undefined
    if (!pull || !item || pull.typed) return // a typed value holds until Enter
    const ray = engine.pointerRay(input.screen.x, input.screen.y)
    if (!ray) return
    const free = !controller.snapping || (pull.kind === 'top' ? input.alt : input.shift)
    const near = (value: number, screen: { x: number; y: number }) => {
      const at =
        pull.kind === 'top'
          ? engine.screenOf(pull.anchor[0], pull.anchor[1], value)
          : engine.screenOf(
              pull.anchor[0] + pull.out[0] * value,
              pull.anchor[1] + pull.out[1] * value,
              pull.at,
            )
      return pull.kind === 'top'
        ? Math.abs(at.y - screen.y)
        : Math.hypot(at.x - screen.x, at.y - screen.y)
    }
    // Caught by what is within a few pixels of the pointer, unless free.
    pull.caught = null
    if (!free) {
      let best = CATCH_PX
      for (const c of pull.catches) {
        const d = near(c.value, input.screen)
        if (d <= best) [pull.caught, best] = [c, d]
      }
    }
    let amount: number
    if (pull.kind === 'top') {
      const at = heightOnRay(ray, pull.anchor)
      if (at === null) return
      const base = wallBase(item)
      amount = pull.caught
        ? pull.caught.value - base
        : steppedHeight(at - engine.floorHeight() - base)
    } else {
      // On the level plane it was taken at, how far out of the face the pointer is.
      const [ox, oy, oz] = ray.origin
      const [dx, dy, dz] = ray.direction
      const t = Math.abs(dz) > 1e-9 ? (engine.floorHeight() + pull.at - oz) / dz : -1
      if (t <= 0) return
      const x = ox + dx * t - pull.anchor[0]
      const y = oy + dy * t - pull.anchor[1]
      const out = x * pull.out[0] + y * pull.out[1]
      if (pull.caught) amount = pull.caught.value
      else if (pull.kind === 'thickness') {
        const thickness = controller.builtWall(pull.original).thickness
        amount = Math.round((thickness + out) / THICKNESS_STEP) * THICKNESS_STEP - thickness
      } else amount = Math.round(out / SIDE_STEP) * SIDE_STEP
    }
    if (Math.abs(amount - pull.amount) > 1e-9) pullTo(amount)
    else showPull()
  }

  /** The pull done (its step sealed), or given up (its step dropped). */
  const endPull = (cancel: boolean): void => {
    const pull = pulling
    if (!pull) return
    if (cancel) controller.history.discard(pull.merge)
    else controller.history.seal()
    pulling = null
    controller.keyHook = null
    showPull()
  }

  /** Keys while a face is pulled: a value typed (a top's height, how far a side goes, a
   * thickness, an end's length), Enter to take it, Escape to give up. */
  const pullKey = (key: string): boolean => {
    const pull = pulling
    if (!pull) return false
    if (/^[0-9.,]$/.test(key) || (key === '-' && !pull.typed && pull.kind === 'side'))
      pull.typed += key
    else if (key === 'Backspace') pull.typed = pull.typed.slice(0, -1)
    else if (key === 'Escape') endPull(true)
    else if (key === 'Enter') {
      const typed = Math.round(Number(pull.typed.replace(',', '.')) * 1000) / 1000
      if (pull.typed && Number.isFinite(typed)) {
        if (pull.kind === 'top' && typed >= PULL_MIN) pullTo(typed)
        else if (pull.kind === 'side') pullTo(typed)
        else if (pull.kind === 'thickness')
          pullTo(typed - controller.builtWall(pull.original).thickness)
        else if (pull.kind === 'end')
          pullTo(typed - (endFrame(pull.original, pull.end!)?.length ?? typed))
      }
      endPull(false)
    }
    showPull()
    return true // nothing else while pulling: no tool switches mid-gesture
  }

  engine.setInputHandler({
    down: (input) => {
      if (input.button !== 0 || input.space) return false
      if (pulling) return true // a typed height waits for Enter
      const handle = engine.renderMode === '3d' ? handleAt(input.screen.x, input.screen.y) : null
      if (handle) {
        dragging = { handle, merge: `vertical-${++drags}` }
        lightFace(null)
        refreshHandles()
        return true
      }
      const hit =
        engine.renderMode === '3d' ? engine.raycastScene(input.screen.x, input.screen.y) : null
      // Ctrl drags the whole wall, as in 2D: its faces are pulled without it.
      if (hit && !input.mod && startPull(hit, input)) return true
      const owned = controller.down(toTool(input))
      lightFace(null) // until the pointer moves again
      return owned
    },
    move: (input) => {
      if (dragging) {
        drag(input)
        return
      }
      if (pulling) {
        movePull(input)
        return
      }
      controller.move(toTool(input))
      const overHandle = engine.renderMode === '3d' && handleAt(input.screen.x, input.screen.y)
      lightFace(overHandle ? null : lastHit)
      keepWhole()
    },
    up: (input) => {
      if (dragging) {
        controller.history.seal()
        dragging = null
        refreshHandles()
        return
      }
      if (pulling) {
        if (!pulling.typed) endPull(false)
        return
      }
      controller.up(toTool(input))
    },
    leave: () => {
      lastHit = null
      lightFace(null)
      keepWhole()
    },
  })
  const stopOverlay = controller.on('overlay', (model) => {
    overlay.group.position.y = engine.floorHeight() // on the current floor, in 3D
    overlay.update(model, scale)
    refreshHandles()
    keepWhole()
    if (lit && !controller.selection.has(lit)) lightFace(null) // no longer selected
  })
  const stopFade = controller.on('fade', ({ factor }) => {
    overlay.fade('touched', factor)
    overlay.fade('gone', factor)
  })
  const stopFrame = engine.on('frame', () => {
    const now = engine.pixelScale()
    if (Math.abs(now - scale) > scale * 0.02) {
      scale = now
      controller.refresh() // handle sizes and tolerances follow the zoom
    }
  })
  // In 3D, a click on nothing (not a drag: that orbits) clears the selection.
  const stopPick = engine.on('pick', ({ entityId }) => {
    if (engine.renderMode === '3d' && !entityId) controller.selection.clear()
  })
  const stopMode = engine.on('mode', () => {
    scale = engine.pixelScale()
    endPull(false)
    lightFace(null)
    controller.refresh()
  })
  overlay.update(controller.overlay, scale)
  keepWhole()
  return () => {
    stopOverlay()
    stopFade()
    stopFrame()
    stopMode()
    stopPick()
    endPull(false)
    engine.setInputHandler(null)
    engine.showFace(null)
    engine.removeOverlay(overlay.group)
    engine.removeOverlay(pulled.group)
    pulled.dispose()
    engine.removeOverlay(handles.group)
    overlay.dispose()
    handles.dispose()
  }
}
