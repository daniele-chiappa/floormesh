/**
 * Editing one floor of a map's draft, without the UI: loading the sketch,
 * saving it with the draft's ETag (automatically, shortly after changes),
 * conflicts with other editors, and the server's preview of the floor.
 *
 * A conflict (412) is never resolved silently: the page offers to reload the
 * draft (losing local changes) or to overwrite it (the editor's explicit choice).
 */

import { ApiError } from '@/api/http'
import { i18n } from '@/i18n'
import { changedBy } from '@/lib/changed-by'
import { Emitter } from '@floormesh/engine/events'
import { commands, SketchModel, type EditorItem, type History } from '@floormesh/engine/editor'
import type {
  DraftCheck,
  DraftInfo,
  FloorEdit,
  FloorEdited,
  FloorPreview,
  FloorScene,
  MapInfo,
  SketchDocument,
  WallType,
  WsDraft,
} from '@floormesh/contracts'

export interface EditorApi {
  openDraft(slug: string): Promise<DraftInfo>
  fetchSketch(slug: string, floor: string): Promise<{ data: SketchDocument; etag: string | null }>
  saveSketch(
    slug: string,
    floor: string,
    sketch: SketchDocument,
    etag?: string | null,
  ): Promise<DraftInfo>
  /** The sketch and what the floor's drawings hide, saved at once (one revision). */
  editFloor(
    slug: string,
    floor: string,
    edit: FloorEdit,
    etag?: string | null,
  ): Promise<FloorEdited>
  previewFloor(slug: string, floor: string): Promise<FloorPreview>
  publishMap(slug: string): Promise<MapInfo>
  checkDraft(slug: string): Promise<DraftCheck>
}

export type SaveState = 'saved' | 'unsaved' | 'saving' | 'conflict' | 'error'

export interface SessionEvents extends Record<string, unknown> {
  change: void
  /** The sketch was loaded again: the page builds a new editor on `model`. */
  loaded: { model: SketchModel }
}

export interface Timers {
  set(callback: () => void, ms: number): unknown
  clear(handle: unknown): void
}

const browserTimers: Timers = {
  set: (callback, ms) => setTimeout(callback, ms),
  clear: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
}

export class EditorSession {
  model = new SketchModel()
  draft: DraftInfo | null = null
  etag: string | null = null
  state: SaveState = 'saved'
  error: string | null = null
  preview: FloorPreview | null = null
  /** The last check of the draft, before publishing. */
  check: DraftCheck | null = null
  /** The floor's drawings: the preview without the sketch's own primitives. */
  base: FloorScene | null = null
  autosaveMs = 1500

  private history: History | null = null
  /** Someone's agent is at work on the draft (ADR-0071): nothing is changed, nor saved. */
  private locked = false
  private timer: unknown = null
  private saving: Promise<void> | null = null
  private previewIds = new Set<string>()
  /** Drawing elements converted in this session, and the items made of them: hidden while
   * the sketch holds one of those (their own id, or walls of two double lines, ADR-0062). */
  private readonly converted = new Map<string, readonly string[]>()
  private reconciling: Promise<void> = Promise.resolve()
  /** The draft's revisions this session saved: their `draft` messages are its own. */
  private readonly saved = new Set<string>()
  /** Revisions this page is making without the sketch, their answers still to come. */
  private readonly adopting = new Set<Promise<unknown>>()
  /** The sketch loaded again for a `draft` message: one at a time, in order. */
  private loading: Promise<void> | null = null
  /** The floor built again after that, in order too. */
  private previewing: Promise<void> = Promise.resolve()
  private readonly events = new Emitter<SessionEvents>()

  constructor(
    readonly slug: string,
    readonly floor: string,
    private readonly api: EditorApi,
    private readonly timers: Timers = browserTimers,
  ) {}

  on<K extends keyof SessionEvents>(event: K, listener: (payload: SessionEvents[K]) => void) {
    return this.events.on(event, listener)
  }

  /** Follow the editor's history: changes schedule a save. */
  attach(history: History): () => void {
    this.history = history
    history.locked = this.locked
    return history.on('change', ({ dirty }) => {
      if (this.state === 'conflict') return
      if (dirty) {
        this.state = this.saving ? 'saving' : 'unsaved'
        this.schedule()
      } else if (!this.saving) {
        this.state = 'saved'
      }
      this.changed()
      // Undone or redone, a conversion shows its original again, or hides it again.
      if (this.converted.size) this.reconcile()
    })
  }

  /** A revision of the draft this page makes without the sketch (a drawing uploaded for
   * the agent): its own, nothing to load again, though its `draft` message come first. */
  async adopt(making: Promise<DraftInfo>): Promise<DraftInfo> {
    const made = making.then((draft) => {
      this.draft = draft
      this.etag = draft.etag
      this.saved.add(draft.etag)
      return draft
    })
    const answer = made.catch(() => undefined)
    this.adopting.add(answer)
    try {
      return await made
    } finally {
      this.adopting.delete(answer)
    }
  }

  /** Leave the draft alone while someone's agent is at work on it (`on`), or no more. */
  lock(on: boolean): void {
    this.locked = on
    if (this.history) this.history.locked = on
    if (on) this.cancelTimer()
  }

  get isLocked(): boolean {
    return this.locked
  }

  async load(): Promise<void> {
    await this.loadSketch()
    await this.refreshPreview([...this.model.ids()])
  }

  /** The draft and the floor's sketch as they are now, which `loaded` gives the page. */
  private async loadSketch(): Promise<void> {
    this.draft = await this.api.openDraft(this.slug)
    const { data, etag } = await this.api.fetchSketch(this.slug, this.floor)
    this.etag = etag ?? this.draft.etag
    this.model = SketchModel.from(data)
    this.state = 'saved'
    this.error = null
    this.events.emit('loaded', { model: this.model })
  }

  /** The floor as last built for a `draft` message the session followed (tests). */
  previewed(): Promise<void> {
    return this.previewing
  }

  /** Save now (Ctrl+S, before publishing). `overwrite` ignores someone else's newer change. */
  async save(overwrite = false): Promise<void> {
    this.cancelTimer()
    if (this.saving) await this.saving
    const history = this.history
    if (this.locked) return
    if (!overwrite && (this.state === 'conflict' || (history && !history.dirty))) return
    await this.persist((sketch) =>
      this.api.saveSketch(this.slug, this.floor, sketch, overwrite ? null : this.etag),
    )
  }

  /**
   * Save the sketch and hide or show elements of the drawings in one request: one revision
   * of the draft, so that a conversion and its original's hiding never come apart. Whether
   * it was saved.
   */
  /** The map's own kinds of walls (ADR-0062), saved with the sketch as it is. */
  get wallTypes(): WallType[] {
    const types = (this.draft?.manifest as { wall_types?: unknown } | undefined)?.wall_types
    return Array.isArray(types) ? (types as WallType[]) : []
  }

  async saveWallTypes(types: readonly WallType[]): Promise<boolean> {
    return this.commit({ wall_types: [...types] })
  }

  private async commit(change: Pick<FloorEdit, 'hide' | 'show' | 'wall_types'>): Promise<boolean> {
    if (this.locked) return false
    this.cancelTimer()
    if (this.saving) await this.saving
    if (this.state === 'conflict') return false
    return this.persist(async (sketch) => {
      const edited = await this.api.editFloor(
        this.slug,
        this.floor,
        { sketch, ...change },
        this.etag,
      )
      return edited.draft
    })
  }

  /** Send the sketch as it is with `send`; the history marks what the server has. */
  private async persist(send: (sketch: SketchDocument) => Promise<DraftInfo>): Promise<boolean> {
    const history = this.history
    const snapshot = history?.state
    const sketch = this.model.toDocument()
    this.state = 'saving'
    this.changed()
    this.saving = (async () => {
      try {
        const draft = await send(sketch)
        this.draft = draft
        this.etag = draft.etag
        this.saved.add(draft.etag)
        this.error = null
        // The server has the snapshot: edits made while saving (undo included) stay unsaved.
        if (history && snapshot !== undefined) history.markSaved(snapshot)
        this.state = history?.dirty ? 'unsaved' : 'saved'
        if (history?.dirty) this.schedule()
      } catch (failure) {
        if (failure instanceof ApiError && failure.status === 412) {
          this.state = 'conflict'
          this.error = i18n.global.t('editorSession.someoneElse')
        } else {
          this.state = 'error'
          this.error = failure instanceof Error ? failure.message : String(failure)
        }
      } finally {
        this.saving = null
        this.changed()
      }
    })()
    await this.saving
    const outcome = this.state as SaveState
    const saved = outcome === 'saved' || outcome === 'unsaved'
    if (saved) {
      await this.refreshPreview(sketch.features?.map((f) => String(f.properties.id)) ?? [])
    }
    return saved
  }

  /** Ids of the floor's drawing elements that `suppress` hides. */
  get hidden(): string[] {
    const floors = (this.draft?.manifest?.floors ?? []) as { id?: unknown; suppress?: unknown }[]
    const suppress = floors.find((f) => f.id === this.floor)?.suppress
    return Array.isArray(suppress) ? suppress.map(String) : []
  }

  /** Hide elements of the drawings, or show them again (`hide: false`), saving the sketch
   * with it. */
  async suppress(ids: readonly string[], hide = true): Promise<boolean> {
    return this.commit(hide ? { hide: [...ids] } : { show: [...ids] })
  }

  /**
   * Copy a drawing element into the sketch (undoable, with the same id) and hide
   * the original, so that it can be edited like anything drawn here.
   */
  async convert(item: EditorItem): Promise<boolean> {
    return (await this.convertMany([item], 'Convert to sketch')) > 0
  }

  /**
   * Copy elements of the drawings into the sketch as `items` (their ids), in one undoable
   * step named `label`, and hide the originals; undoing it shows them again. Items whose
   * id the sketch already holds are left out. The originals are the items' ids, or those
   * given (walls made of double lines, ADR-0062). How many were converted.
   */
  async convertMany(
    items: readonly EditorItem[],
    label: string,
    originals?: readonly string[],
  ): Promise<number> {
    const history = this.history
    const fresh = items.filter((item) => !this.model.get(item.id))
    if (!history || !fresh.length) return 0
    history.execute(new commands.Add(fresh, label))
    const ids = fresh.map((item) => item.id)
    // The items and their originals' hiding at once.
    if (!(await this.suppress(originals ?? ids))) return 0
    if (originals) for (const original of originals) this.converted.set(original, ids)
    else for (const id of ids) this.converted.set(id, [id])
    return ids.length
  }

  /** Hide the converted elements the sketch holds, show again those it no longer does. */
  private reconcile(): void {
    this.reconciling = this.reconciling.then(async () => {
      const hidden = new Set(this.hidden)
      const held = (id: string) => this.converted.get(id)!.some((item) => this.model.get(item))
      const ids = [...this.converted.keys()]
      const hide = ids.filter((id) => held(id) && !hidden.has(id))
      const show = ids.filter((id) => !held(id) && hidden.has(id))
      if (hide.length || show.length) await this.commit({ hide, show })
    })
  }

  /** Waits for the hiding and showing that undo and redo started (tests, publishing). */
  settled(): Promise<void> {
    return this.reconciling
  }

  /**
   * Follow a change of the draft someone else made (a `draft` message): with nothing to
   * save, load the draft again; with changes, keep them and stop saving, as at a conflict,
   * saying who changed it. What it did: `own` (this session's save), `reloaded`, `loaded`
   * (loaded again already, for an earlier message: revisions came close together), `kept`.
   */
  async followed(change: WsDraft): Promise<'own' | 'reloaded' | 'loaded' | 'kept'> {
    if (change.change === 'agent') return 'own' // an agent's turn began or ended: no edit
    if (this.saving) await this.saving
    if (this.adopting.size) await Promise.all(this.adopting)
    while (this.loading) await this.loading
    if (change.etag !== null && this.saved.has(change.etag)) return 'own'
    if (change.etag !== null && change.etag === this.etag) {
      return change.change === 'current' ? 'own' : 'loaded'
    }
    const history = this.history
    if (this.state === 'saved' && !history?.dirty) {
      // The elements first, so that what changed shows at once; the floor built after.
      this.cancelTimer()
      this.loading = this.loadSketch().finally(() => (this.loading = null))
      await this.loading
      const ids = [...this.model.ids()]
      this.previewing = this.previewing.then(() => this.refreshPreview(ids))
      return 'reloaded'
    }
    this.cancelTimer()
    this.state = 'conflict'
    this.error = i18n.global.t('editorSession.changedSince', { who: changedBy(change) })
    this.changed()
    return 'kept'
  }

  /** Throw local changes away and load the draft as it is now. */
  async reload(): Promise<void> {
    this.cancelTimer()
    await this.load()
  }

  /** Save what is unsaved, then check the whole draft (every floor, clashes with other maps). */
  async runCheck(): Promise<DraftCheck | null> {
    await this.save()
    if (this.state === 'conflict' || this.state === 'error') return null
    this.check = await this.api.checkDraft(this.slug)
    this.changed()
    return this.check
  }

  /**
   * Save, check, then publish. Errors stop it; warnings stop it too unless
   * `confirm` accepts them.
   */
  async publish(confirm: (warnings: number) => boolean = () => true): Promise<MapInfo | null> {
    const check = await this.runCheck()
    if (!check) throw new Error(this.error ?? i18n.global.t('editorSession.notSaved'))
    if (!check.ok) return null
    const warnings = check.issues.filter((i) => i.severity === 'warning').length
    if (warnings && !confirm(warnings)) return null
    return this.api.publishMap(this.slug)
  }

  async refreshPreview(sketchIds: readonly string[] = [...this.previewIds]): Promise<void> {
    try {
      this.preview = await this.api.previewFloor(this.slug, this.floor)
      this.previewIds = new Set(sketchIds)
      const scene = this.preview.scene
      this.base = {
        ...scene,
        primitives: scene.primitives.filter((p) => !this.fromSketch(p)),
      }
    } catch (failure) {
      this.preview = null
      this.error = failure instanceof Error ? failure.message : String(failure)
    }
    this.changed()
  }

  /**
   * Whether a primitive of the preview was built from the sketch: its id is a
   * sketch item's, or derived from one (`<id>:...`: the pieces of a wall cut
   * by a door, a door's lintel and sill, ADR-0022). What says it is drawn on
   * another floor (`from`: stairs' voids, a shaft's walls and doors, ADR-0064)
   * is not, whatever its id: ids are a floor's own.
   */
  private fromSketch(primitive: { id: string; properties: Record<string, unknown> }): boolean {
    const from = primitive.properties.from
    if (typeof from === 'string' && from && from !== this.floor) return false
    const id = primitive.id
    if (this.previewIds.has(id)) return true
    for (let at = id.indexOf(':'); at > 0; at = id.indexOf(':', at + 1)) {
      if (this.previewIds.has(id.slice(0, at))) return true
    }
    return false
  }

  dispose(): void {
    this.cancelTimer()
    this.events.clear()
  }

  private schedule(): void {
    this.cancelTimer()
    this.timer = this.timers.set(() => {
      this.timer = null
      void this.save()
    }, this.autosaveMs)
  }

  private cancelTimer(): void {
    if (this.timer !== null) this.timers.clear(this.timer)
    this.timer = null
  }

  private changed(): void {
    this.events.emit('change', undefined)
  }
}

export { changedBy }
