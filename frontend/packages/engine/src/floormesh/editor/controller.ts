/**
 * The editor as the engine's host sees it: tools, history, selection and
 * snapping behind one pointer and keyboard interface, and the overlay to draw.
 *
 * Pointer positions are site metres. The controller never touches Three.js:
 * `EditorOverlay` draws its `overlay`, and tests drive it with plain events.
 */

import type { SketchGeometry, WallType } from '@floormesh/contracts'
import { Emitter } from '../../core/events'
import { Add, History, Replace } from './commands'
import { duplicate, rackRow, series, type RackRowOptions, type SeriesOptions } from './arrange'
import { idPrefix, type EditorDocument, type EditorItem } from './document'
import { openRing, type Pt, type Rect } from '../../core/editor/geometry'
import { hitItem, itemsInRect } from './hittest'
import { measure, formatArea, formatLength } from './measure'
import { emptyOverlay, type OverlayLine, type OverlayModel } from './overlay-model'
import { referenceSource, type ReferenceItem } from './reference'
import { Selection } from '../../core/editor/selection'
import { centroid, ringsOf, vertices } from './shapes'
import { DEFAULT_SNAP, Snapper, type SnapOptions } from './snap'
import { WallTool, type WallPrompt, type WallSettings } from './wall-tool'
import { StairsTool, type StairsDrawn, type StairsSettings } from './stairs-tool'
import { OpeningTool, type OpeningSettings } from './opening-tool'
import { AFTER, atDistance, BEFORE, distancesOf, isOpening } from './hosting'
import { isWall, segmentsOf, setSegmentLength, wallDimensions } from './dimensions'
import { curvedGeometry, itemMidpoints } from './arcs'
import { makeBuilding, withFollowers } from './network'
import { builtWall, riseOf, type PreviewOptions } from './preview'
import { offsetEach } from './faces'
import { sideMarks } from './shafts'
import { buildingGroup, buildingOf, moveBuilding } from './buildings'
import {
  add,
  FillTool,
  MeasureTool,
  PathTool,
  PointTool,
  RectangleTool,
  SelectTool,
  outline,
  type DrawKind,
  type Tool,
  type ToolContext,
  type ToolInput,
  type ToolName,
} from './tools'

/** Picked elements of the drawings outlined in the overlay, at most. */
const MAX_PICKED_OUTLINES = 2000
/** Walls' dimensions shown when all are, at most: labels are elements of the page. */
export const MAX_DIMENSIONS = 400

export interface EditorOptions {
  document: EditorDocument
  /** Pixels per metre now (the engine's zoom), to turn pixel tolerances into metres. */
  scale: () => number
  /** Properties for new items on the active layer. */
  create: ToolContext['create']
  locked?: (item: EditorItem) => boolean
  /** Hit and snap tolerance, pixels. */
  tolerancePx?: number
  snap?: Partial<SnapOptions>
  /** What walls are built as besides the sketch: the storey's height, the map's types. */
  preview?: () => PreviewOptions
}

export interface KeyInput {
  key: string
  shift: boolean
  alt: boolean
  mod: boolean
}

export interface ControllerEvents extends Record<string, unknown> {
  /** The overlay changed: draw it again. */
  overlay: OverlayModel
  tool: { tool: ToolName }
  /**
   * Elements of the drawings were picked, by a click (Shift adds or takes one away) or a
   * box over no shape of the sketch: to hide them or convert them. `item` is the first.
   */
  drawing: { item: ReferenceItem | null; items: readonly ReferenceItem[] }
  /** The fill tool clicked: work out the area around `point`, then `showFill` it. */
  fill: { point: Pt }
  /** The area shown changed: found (`ring`), or kept, given up with Escape, left (`null`). */
  area: { ring: readonly Pt[] | null }
  /** A wall's dimension was clicked (ADR-0062): ask another length, then `setLength`. */
  dimension: { item: string; segment: number; at: Pt; length: number }
  /** How much of their colour what a revision touched keeps (`fadeTouched`). */
  fade: { factor: number }
}

export class EditorController {
  readonly history: History
  readonly selection = new Selection()
  readonly snapper: Snapper
  private readonly events = new Emitter<ControllerEvents>()
  private readonly tools: Record<ToolName, Tool>
  private readonly wallTool: WallTool
  private readonly stairsTool: StairsTool
  /** The walls' faces as built, until the sketch changes: what the Stairs tool snaps to. */
  private faces: Pt[][] | null = null
  /** A shaft whose door's side the next click picks (`pickSide`). */
  private picking: { id: string; done: (side: number | null) => void } | null = null
  private readonly openingTool: OpeningTool
  private active: Tool
  private drawings: readonly ReferenceItem[] = []
  private snapToDrawings = true
  private pickedDrawings: readonly ReferenceItem[] = []
  /** The area the fill tool found, until it is kept or given up. */
  private filled: { ring: Pt[]; label: string | null } | null = null
  private snapOn = true
  /** Every wall's dimensions shown, not only the selection's. */
  private allDimensions = false
  private dirtyIndex = true
  /** The drawings changed (or snapping to them): index them again, once. */
  private dirtyDrawings = true
  private readonly cleanups: (() => void)[] = []
  private last: OverlayModel = emptyOverlay()
  private readonly context: ToolContext
  /** What a revision of the draft touched (ADR-0071), drawn until `clearTouched`. */
  private touched: readonly string[] = []
  private touchedDrawings: readonly ReferenceItem[] = []
  private gone: OverlayLine[] = []

  constructor(private readonly options: EditorOptions) {
    this.history = new History(options.document)
    this.snapper = new Snapper({ ...DEFAULT_SNAP, ...options.snap })
    const context: ToolContext = (this.context = {
      document: options.document,
      history: this.history,
      selection: this.selection,
      snapper: this.snapper,
      tolerance: () => this.tolerance(),
      snapping: () => {
        this.ensureIndex()
        return this.snapOn
      },
      create: options.create,
      locked: options.locked ?? (() => false),
      pickDrawing: (point, tolerance, additive) => this.pickDrawing(point, tolerance, additive),
      pickDrawingsIn: (rect, mode, additive) => this.pickDrawingsIn(rect, mode, additive),
      fill: (point) => this.events.emit('fill', { point }),
      wallHeight: (item) => this.wallHeight(item),
      rise: (to) => {
        const preview = this.options.preview?.()
        return preview?.floor ? riseOf(preview.floors, preview.floor, to) : null
      },
      wallFaces: () => this.wallFaces(),
    })
    this.tools = {
      select: new SelectTool(context),
      rectangle: new RectangleTool(context),
      polygon: new PathTool(context, 'polygon'),
      polyline: new PathTool(context, 'polyline'),
      wall: (this.wallTool = new WallTool(context)),
      stairs: (this.stairsTool = new StairsTool(context)),
      opening: (this.openingTool = new OpeningTool(context)),
      point: new PointTool(context),
      fill: new FillTool(context),
      measure: new MeasureTool(context),
    }
    this.active = this.tools.select
    this.cleanups.push(
      options.document.on('change', () => {
        this.dirtyIndex = true
        this.faces = null
        this.selection.retain((id) => options.document.get(id) !== undefined)
        this.refresh()
      }),
      this.selection.on('change', ({ ids }) => {
        if (ids.length) this.selectDrawing(null)
        this.refresh()
      }),
    )
  }

  get document(): EditorDocument {
    return this.options.document
  }

  get tool(): ToolName {
    return this.active.name
  }

  get overlay(): OverlayModel {
    return this.last
  }

  get snapping(): boolean {
    return this.snapOn
  }

  set snapping(on: boolean) {
    this.snapOn = on
    this.refresh()
  }

  get grid(): number | null {
    return this.snapper.options.grid
  }

  set grid(step: number | null) {
    this.snapper.options = { ...this.snapper.options, grid: step }
  }

  setTool(name: ToolName): void {
    if (name === this.active.name) return
    this.active.cancel()
    this.active = this.tools[name]
    this.filled = null
    this.events.emit('tool', { tool: name })
    this.refresh()
  }

  /** With the Opening tool, the wall an opening would go on (iteration 19: it stands whole). */
  get openingWall(): string | null {
    return this.active === this.openingTool ? this.openingTool.target : null
  }

  /** What the Wall tool draws (ADR-0062): its bar, which the host keeps. */
  get wallSettings(): WallSettings {
    return this.wallTool.settings
  }

  set wallSettings(settings: WallSettings) {
    this.wallTool.settings = { ...settings }
    this.refresh()
  }

  /** What the Stairs tool draws (ADR-0064): its panel, which the host keeps. */
  get stairsSettings(): StairsSettings {
    return this.stairsTool.settings
  }

  set stairsSettings(settings: StairsSettings) {
    this.stairsTool.settings = { ...settings }
    this.refresh()
  }

  /** The stairs being drawn, up to the pointer, with their steps; `null` before. */
  get stairsDrawn(): StairsDrawn | null {
    return this.active === this.stairsTool ? this.stairsTool.drawn : null
  }

  /** An outline's corners as drawn, open: an elevator's shaft. */
  private cornersOf(id: string): Pt[] | null {
    const item = this.document.get(id)
    if (item?.geometry.type !== 'Polygon') return null
    const ring = ringsOf(item.geometry)[0]
    return ring && ring.length >= 4 ? openRing(ring) : null
  }

  /** The walls' faces as built (their thickness and side), lines on the plan. */
  private wallFaces(): readonly (readonly Pt[])[] {
    if (this.faces) return this.faces
    const faces: Pt[][] = []
    for (const id of this.document.ids()) {
      const item = this.document.get(id)
      if (item?.properties.generator !== 'wall' || item.geometry.type === 'Point') continue
      const closed = item.geometry.type === 'Polygon'
      const ring = ringsOf(curvedGeometry(item))[0]
      if (!ring) continue
      const points = closed ? openRing(ring) : ring
      const [left, right] = this.builtWall(item).offsets
      const segments = closed ? points.length : points.length - 1
      for (const shift of [left, -right]) {
        const face = offsetEach(points, Array<number>(segments).fill(shift), closed)
        faces.push(closed ? [...face, face[0]!] : face)
      }
    }
    return (this.faces = faces)
  }

  /** A wall's height as built (its own, its type's, up to the floor above): what its
   * segments that say none of their own stand for (iteration 19). */
  wallHeight(item: EditorItem): number {
    return this.builtWall(item).height
  }

  /** Metres up to the floor above, when the manifest tells. */
  get storeyHeight(): number | null {
    return this.options.preview?.().storeyHeight ?? null
  }

  /** A wall as built: its height, whether it is the floor above's (`to_storey`), its
   * thickness and where its faces stand from its line. */
  builtWall(item: EditorItem): ReturnType<typeof builtWall> {
    return builtWall(item, this.options.preview?.())
  }

  /** The map's kinds of walls (ADR-0062), for the Wall and Opening tools. */
  set wallTypes(types: ReadonlyMap<string, WallType>) {
    this.wallTool.types = types
    this.openingTool.types = types
    this.faces = null
  }

  /** What the Opening tool places (ADR-0062): its bar, which the host keeps. */
  get openingSettings(): OpeningSettings {
    return this.openingTool.settings
  }

  set openingSettings(settings: OpeningSettings) {
    this.openingTool.settings = { ...settings }
    this.refresh()
  }

  /** Whether every wall's dimensions are shown, not only the selected walls'. */
  get dimensions(): boolean {
    return this.allDimensions
  }

  set dimensions(on: boolean) {
    this.allDimensions = on
    this.refresh()
  }

  /** A dimension was clicked: tell the host, which asks for another length. */
  askDimension(item: string, segment: number): void {
    if (segment === BEFORE || segment === AFTER) {
      // An opening's distance from its wall's corner (ADR-0062).
      const opening = this.document.get(item)
      const wall = opening && this.document.get(String(opening.properties.wall))
      const found = opening && wall ? distancesOf(opening, wall) : null
      if (!found) return
      const before = segment === BEFORE
      const at = before ? found.atBefore : found.atAfter
      this.events.emit('dimension', {
        item,
        segment,
        at,
        length: before ? found.before : found.after,
      })
      return
    }
    const wall = this.document.get(item)
    const found = wall ? segmentsOf(wall)[segment] : undefined
    if (!found) return
    const at: Pt = [(found.a[0] + found.b[0]) / 2, (found.a[1] + found.b[1]) / 2]
    const length = Math.hypot(found.b[0] - found.a[0], found.b[1] - found.a[1])
    this.events.emit('dimension', { item, segment, at, length })
  }

  /** A wall's segment made `length` long: its end moves, the walls there follow. */
  setLength(item: string, segment: number, length: number): boolean {
    if (segment === BEFORE || segment === AFTER) {
      // An opening `length` metres from its wall's corner, within its segment.
      const opening = this.document.get(item)
      const wall = opening && this.document.get(String(opening.properties.wall))
      const moved = opening && wall ? atDistance(opening, wall, segment, length) : null
      if (!opening || !moved) return false
      this.history.execute(new Replace('Move opening', [opening], [moved]))
      return true
    }
    const command = withFollowers(
      this.document,
      setSegmentLength(this.document, item, segment, length),
    )
    if (!command) return false
    this.history.execute(command)
    return true
  }

  /**
   * The selected walls, drawn before the Wall tool, made a building (ADR-0062) when they
   * close a ring; else why not.
   */
  makeBuilding(ids: readonly string[] = this.selection.ids): string | null {
    let number = 0
    for (const id of this.document.ids()) {
      const item = this.document.get(id)
      const n = Number(item?.properties.generator === 'building' ? item.properties.number : NaN)
      if (Number.isFinite(n)) number = Math.max(number, n)
    }
    const made = makeBuilding(this.document, ids, this.document.newId('building'), number + 1)
    if ('problem' in made) return made.problem
    this.history.execute(made.command)
    return null
  }

  /**
   * Items made elsewhere (the zones of a union, ADR-0062) added in one undo, each with a new
   * id from its layer, and selected; their ids.
   */
  addItems(made: readonly Omit<EditorItem, 'id'>[], label = 'Add'): string[] {
    const taken = new Set<string>()
    const items = made.map((item) => {
      const id = this.document.newId(idPrefix(item.properties.layer), taken)
      taken.add(id)
      const properties = Object.fromEntries(
        Object.entries(item.properties).filter(([, value]) => value !== null),
      ) as EditorItem['properties']
      return { id, geometry: item.geometry, properties: { ...properties, id } }
    })
    if (!items.length) return []
    this.history.execute(new Add(items, label))
    this.selection.set(items.map((item) => item.id))
    this.refresh()
    return items.map((item) => item.id)
  }

  /** The building one of the selected items is part of; `null` for none (ADR-0062). */
  get selectedBuilding(): string | null {
    return (
      this.selection.ids.map((id) => buildingOf(this.document, id)).find((b) => b !== null) ?? null
    )
  }

  /** The building of the selection selected whole, with what goes with it (`B`). */
  selectBuilding(): boolean {
    const building = this.selectedBuilding
    if (!building) return false
    this.selection.set(buildingGroup(this.document, building))
    this.refresh()
    return true
  }

  /** A building and what goes with it turned `degrees` about its middle, then moved by
   * `(dx, dy)`, in one undo; it is selected whole. */
  moveBuilding(building: string, dx: number, dy: number, degrees = 0): boolean {
    const command = moveBuilding(this.document, building, dx, dy, degrees)
    if (!command) return false
    this.history.execute(command)
    this.selection.set(buildingGroup(this.document, building))
    this.refresh()
    return true
  }

  /** The thickness the Wall tool asks for its next segment, where; `null` when it asks none. */
  get wallPrompt(): WallPrompt | null {
    return this.active === this.wallTool ? this.wallTool.prompt : null
  }

  /** The next segment's thickness, as the host's field was answered. */
  answerWall(thickness: number): void {
    this.wallTool.answer(thickness)
    this.refresh()
  }

  /** The floor's drawings: read only, to pick (for hiding or converting) and to snap to. */
  setDrawings(items: readonly ReferenceItem[], options: { snap?: boolean } = {}): void {
    this.drawings = items
    this.snapToDrawings = options.snap ?? true
    this.dirtyDrawings = true
    // Picked elements stay picked as they are drawn now; those gone go.
    const now = new Map(items.map((i) => [i.id, i]))
    this.selectDrawings(this.pickedDrawings.flatMap((d) => now.get(d.id) ?? []))
  }

  /** The first picked element of the drawings. */
  get drawing(): ReferenceItem | null {
    return this.pickedDrawings[0] ?? null
  }

  /** Every picked element of the drawings. */
  get drawingSelection(): readonly ReferenceItem[] {
    return this.pickedDrawings
  }

  selectDrawing(item: ReferenceItem | null): void {
    this.selectDrawings(item ? [item] : [])
  }

  /**
   * Draw what a revision of the draft touched (ADR-0071): the sketch's `ids` added or
   * changed and the drawings' elements shown, and where the items `gone` were; until
   * `clearTouched`, the host fading their lines (`EditorOverlay.fade`).
   */
  markTouched(
    ids: readonly string[],
    gone: readonly EditorItem[] = [],
    drawings: readonly ReferenceItem[] = [],
  ): void {
    this.touched = ids.filter((id) => this.document.get(id))
    this.touchedDrawings = drawings.slice(0, MAX_PICKED_OUTLINES)
    this.gone = gone.flatMap((item) => outline(item, 'gone'))
    this.refresh()
  }

  /** Fade what a revision touched, from 1 (bright) to 0, without drawing it again. */
  fadeTouched(factor: number): void {
    this.events.emit('fade', { factor })
  }

  clearTouched(): void {
    if (!this.touched.length && !this.gone.length && !this.touchedDrawings.length) return
    this.touched = []
    this.touchedDrawings = []
    this.gone = []
    this.refresh()
  }

  /** The sketch's items a revision touched, still drawn so. */
  get touchedIds(): readonly string[] {
    return this.touched
  }

  selectDrawings(items: readonly ReferenceItem[]): void {
    const same =
      items.length === this.pickedDrawings.length &&
      items.every((item, i) => item === this.pickedDrawings[i])
    if (same) return
    this.pickedDrawings = items
    this.events.emit('drawing', { item: items[0] ?? null, items })
    this.refresh()
  }

  private pickDrawing(point: Pt, tolerance: number, additive = false): void {
    const hit = hitItem(referenceSource(this.drawings), point, tolerance)
    const item = hit ? this.drawings.find((d) => d.id === hit.id) : undefined
    if (!additive) this.selectDrawings(item ? [item] : [])
    else if (item && this.pickedDrawings.includes(item)) {
      this.selectDrawings(this.pickedDrawings.filter((d) => d !== item))
    } else if (item) this.selectDrawings([...this.pickedDrawings, item])
  }

  private pickDrawingsIn(rect: Rect, mode: 'contain' | 'touch', additive: boolean): void {
    const found = new Set(itemsInRect(referenceSource(this.drawings), rect, mode))
    const items = this.drawings.filter((d) => found.has(d.id))
    if (!additive) this.selectDrawings(items)
    else
      this.selectDrawings([
        ...this.pickedDrawings,
        ...items.filter((d) => !this.pickedDrawings.includes(d)),
      ])
  }

  /** Show the area the fill tool found (an open ring) with its `label`, or none. */
  showFill(ring: readonly Pt[] | null, label: string | null = null): void {
    this.filled = ring && ring.length >= 3 ? { ring: [...ring], label } : null
    this.events.emit('area', { ring: this.filled?.ring ?? null })
    this.refresh()
  }

  /** The area the fill tool found and shows, if any. */
  get fillArea(): readonly Pt[] | null {
    return this.filled?.ring ?? null
  }

  tolerance(): number {
    return (this.options.tolerancePx ?? 8) / Math.max(1e-6, this.options.scale())
  }

  // --- input -------------------------------------------------------------------------------

  /**
   * The side of an outline the next click is nearest to, numbered from its first point: an
   * elevator's door's side (ADR-0064); `null` when given up (`Escape`, another pick).
   */
  pickSide(id: string): Promise<number | null> {
    this.picking?.done(null)
    return new Promise((resolve) => {
      const picking = {
        id,
        done: (side: number | null) => {
          if (this.picking === picking) this.picking = null
          resolve(side)
          this.refresh()
        },
      }
      this.picking = picking
      this.refresh()
    })
  }

  /** Whether a click picks a side now (`pickSide`). */
  get pickingSide(): boolean {
    return this.picking !== null
  }

  down(input: ToolInput): boolean {
    if (this.picking) {
      const corners = this.cornersOf(this.picking.id)
      this.picking.done(corners ? nearestSide(corners, input.point) : null)
      return true
    }
    const taken = this.active.down(input)
    this.refresh()
    return taken
  }

  move(input: ToolInput): void {
    this.active.move(input)
    this.refresh()
  }

  up(input: ToolInput): void {
    this.active.up(input)
    this.refresh()
  }

  /** Keyboard shortcuts; `true` if the key was used (the host then prevents the default). */
  /** Keys taken before the tools' while a gesture outside them runs: a wall's top pulled
   * in 3D takes a typed height (`connect.ts`). */
  keyHook: ((key: string) => boolean) | null = null

  key(input: KeyInput): boolean {
    if (!input.mod && this.keyHook?.(input.key)) return true
    if (this.picking && input.key === 'Escape') {
      this.picking.done(null)
      return true
    }
    const key = input.key.length === 1 ? input.key.toLowerCase() : input.key
    let used = false
    if (input.mod && key === 'z') used = input.shift ? this.history.redo() : this.history.undo()
    else if (input.mod && key === 'd') used = this.duplicate().length > 0
    else if (input.mod && key === 'y') used = this.history.redo()
    else if (!input.mod && key === 'g') {
      this.snapping = !this.snapOn
      used = true
    } else used = this.active.key(input.key)
    if (!used && input.key === 'Escape' && this.filled) {
      this.showFill(null)
      used = true
    }
    if (!used && input.key === 'Escape' && this.active.name !== 'select') {
      this.setTool('select')
      used = true
    }
    if (!used && !input.mod) {
      const shortcuts: Record<string, ToolName> = {
        v: 'select',
        r: 'rectangle',
        p: 'polygon',
        l: 'polyline',
        w: 'wall',
        s: 'stairs',
        d: 'opening',
        o: 'point',
        f: 'fill',
        m: 'measure',
      }
      const tool = shortcuts[key]
      if (tool) {
        this.setTool(tool)
        used = true
      }
    }
    this.refresh()
    return used
  }

  undo(): void {
    this.active.cancel()
    this.history.undo()
  }

  redo(): void {
    this.active.cancel()
    this.history.redo()
  }

  // --- copies (iteration 15) ------------------------------------------------------------

  /** Copies of the selection moved by `offset` (one grid step right and down by default),
   * selected; their ids. */
  duplicate(offset?: Pt): string[] {
    const step = this.grid ?? 1
    return this.copied(duplicate(this.document, this.selection.ids, offset ?? [step, -step]))
  }

  /** The selection repeated on a grid, itself first; the copies and it end up selected. */
  series(options: SeriesOptions): string[] {
    const ids = [...this.selection.ids]
    const copies = this.copied(series(this.document, ids, options))
    if (copies.length) this.selection.set([...ids, ...copies])
    return copies
  }

  /** The selected rectangle split into a row of racks, all selected; their ids. */
  rackRow(options: RackRowOptions): string[] {
    const [id, ...more] = this.selection.ids
    const row = id && !more.length ? rackRow(this.document, id, options) : null
    if (!row || !this.history.execute(row.command)) return []
    this.selection.set(row.ids)
    return row.ids
  }

  private copied(command: Add | null): string[] {
    if (!command || !this.history.execute(command)) return []
    const ids = command.items.map((item) => item.id)
    this.selection.set(ids)
    return ids
  }

  /** A point snapped as a tool would snap it (for drops from the widget palette). */
  snap(point: Pt): Pt {
    this.ensureIndex()
    if (!this.snapOn) return point
    return this.snapper.snap(point, { tolerance: this.tolerance() }).point
  }

  /** Add an item without a tool (the widget palette drops fixtures); its id, or `null`. */
  place(kind: DrawKind, geometry: SketchGeometry): string | null {
    const id = add(this.context, kind, geometry)
    this.refresh()
    return id
  }

  on<K extends keyof ControllerEvents>(
    event: K,
    listener: (payload: ControllerEvents[K]) => void,
  ): () => void {
    return this.events.on(event, listener)
  }

  dispose(): void {
    for (const cleanup of this.cleanups) cleanup()
    this.events.clear()
  }

  // --- overlay -----------------------------------------------------------------------------

  /** Recompute the overlay (after zooming, too: handles and tolerances depend on it). */
  refresh(): void {
    const model = emptyOverlay()
    const items = this.selection.ids.flatMap((id) => this.document.get(id) ?? [])
    for (const item of items) model.lines.push(...outline(item, 'selection'))
    if (items.length === 1) {
      const [item] = items as [EditorItem]
      model.handles.push(
        ...vertices(item.geometry).map((v) => ({ point: v.point, kind: 'vertex' as const })),
      )
      model.handles.push(
        ...itemMidpoints(item).map(({ point }) => ({ point, kind: 'midpoint' as const })),
      )
      // An elevator's sides, numbered as its doors say them (ADR-0064).
      const corners = item.properties.generator === 'elevator' ? this.cornersOf(item.id) : null
      if (corners)
        sideMarks(corners, 0.35).forEach((at, side) =>
          model.labels.push({ at, text: this.picking ? `side ${side}` : String(side) }),
        )
      const measures = measure(item.geometry)
      // A wall's segments are measured one by one below: no total over them.
      if (item.geometry.type !== 'Point' && !isWall(item)) {
        model.labels.push({
          at: centroid(item.geometry),
          text:
            measures.area === null
              ? formatLength(measures.length)
              : `${formatArea(measures.area)} · ${formatLength(measures.length)}`,
        })
      }
    }
    // Walls' dimensions: the selected walls', or every wall's when asked, as many as fit.
    const dimensioned = this.allDimensions
      ? this.document.ids().flatMap((id) => this.document.get(id) ?? [])
      : items
    for (const wall of dimensioned) {
      if (!isWall(wall)) continue
      const labels = wallDimensions(wall)
      if (model.labels.length + labels.length > MAX_DIMENSIONS) break
      model.labels.push(...labels)
    }
    // The selected openings' distances from their walls' corners (ADR-0062): a click on one
    // asks for another.
    for (const opening of items) {
      if (!isOpening(opening) || typeof opening.properties.wall !== 'string') continue
      const wall = this.document.get(opening.properties.wall)
      const found = wall ? distancesOf(opening, wall) : null
      if (!found) continue
      model.labels.push(
        {
          at: found.atBefore,
          text: formatLength(found.before),
          dimension: { item: opening.id, segment: BEFORE },
        },
        {
          at: found.atAfter,
          text: formatLength(found.after),
          dimension: { item: opening.id, segment: AFTER },
        },
      )
    }
    // The picked elements of the drawings, as many as an overlay draws fluidly.
    for (const picked of this.pickedDrawings.slice(0, MAX_PICKED_OUTLINES)) {
      model.lines.push(
        ...outline(
          { id: picked.id, geometry: picked.geometry, properties: { layer: '' } },
          'drawing',
        ),
      )
    }
    if (this.filled) {
      const { ring, label } = this.filled
      model.lines.push({ points: ring, closed: true, style: 'ghost' })
      if (label) {
        const closed = { type: 'Polygon', coordinates: [[...ring, ring[0]!]] as never } as const
        model.labels.push({ at: centroid(closed), text: label })
      }
    }
    for (const id of this.touched) {
      const item = this.document.get(id)
      if (item) model.lines.push(...outline(item, 'touched'))
    }
    for (const drawn of this.touchedDrawings) {
      model.lines.push(
        ...outline(
          { id: drawn.id, geometry: drawn.geometry, properties: { layer: '' } },
          'touched',
        ),
      )
    }
    model.lines.push(...this.gone)
    // Placing a door or a window, a click in the middle of a wall lands on the wall, not on
    // the dimension written there: dimensions show, and let clicks through (ADR-0062).
    if (this.active.name === 'opening') {
      for (const label of model.labels) delete label.dimension
    }
    const tool = this.active.overlay()
    model.lines.push(...(tool.lines ?? []))
    model.handles.push(...(tool.handles ?? []))
    model.labels.push(...(tool.labels ?? []))
    model.snap = tool.snap ?? null
    this.last = model
    this.events.emit('overlay', model)
  }

  /** The sketch is indexed again after each change; the drawings only when they change. */
  private ensureIndex(): void {
    if (!this.dirtyIndex && !this.dirtyDrawings) return
    const drawings = this.snapToDrawings ? this.drawings : []
    this.snapper.index(this.document, this.dirtyDrawings ? drawings : undefined)
    this.dirtyIndex = this.dirtyDrawings = false
  }
}

/** Which side of an outline a point is nearest to, numbered from its first corner. */
function nearestSide(corners: readonly Pt[], point: Pt): number {
  let best = 0
  let nearest = Infinity
  corners.forEach((a, i) => {
    const b = corners[(i + 1) % corners.length]!
    const [dx, dy] = [b[0] - a[0], b[1] - a[1]]
    const squared = dx * dx + dy * dy
    const t = squared > 0 ? ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / squared : 0
    const k = Math.max(0, Math.min(1, t))
    const away = Math.hypot(point[0] - (a[0] + dx * k), point[1] - (a[1] + dy * k))
    if (away < nearest) [best, nearest] = [i, away]
  })
  return best
}
