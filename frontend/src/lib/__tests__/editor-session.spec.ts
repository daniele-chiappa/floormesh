import { describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/api/http'
import {
  commands,
  History,
  rectangle,
  sketchPrimitives,
  SketchModel,
  type EditorItem,
} from '@floormesh/engine/editor'
import type { DraftInfo, FloorPreview, Issue, SketchDocument } from '@floormesh/contracts'
import { changedBy, EditorSession, type EditorApi, type Timers } from '../editor-session'

type Manifest = DraftInfo['manifest']

function draft(etag: string, manifest: Manifest = null): DraftInfo {
  return {
    version: {
      number: 2,
      status: 'draft',
      floors: ['A1'],
      source_hash: null,
      build_warnings: [],
      revision: Number(etag.split('.')[1]),
      created_at: '2026-09-27T10:00:00Z',
      published_at: null,
    },
    manifest,
    files: [],
    etag,
  }
}

const SKETCH: SketchDocument = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      geometry: rectangle([0, 0], [4, 3]),
      properties: { layer: 'zone:picking', generator: 'zone', id: 'z1', type: 'picking' },
    },
  ],
}

function preview(ids: string[]): FloorPreview {
  const base = { floor: 'A1', tags: [], properties: {}, draw_order: 0, holes: [] }
  const style = { fill: '#ccc', stroke: null, stroke_width: null, opacity: 1, pattern: null }
  const square = [
    [0, 0],
    [1, 0],
    [1, 1],
  ]
  return {
    report: {
      floor: 'A1',
      primitives: {},
      zones: [],
      warning_phrases: [],
      warnings: ['layer x: 1 skipped'],
      layers: {},
      skipped: {},
    },
    sources: [],
    scene: {
      schema_version: 1,
      north: null,
      site: 'hall',
      floor: { id: 'A1', name: null, elevation: 0, height: null, slab: 0.25, ceiling: null },
      bounds: { min: [0, 0], max: [10, 10] },
      primitives: ids.map((id) => ({
        ...base,
        id,
        layer: id.startsWith('cad') ? 'A-WALL' : 'zone:picking',
        kind: 'zone',
        type: 'polygon',
        shape: square,
        style,
      })) as never,
    },
  }
}

/** Timers run by hand. */
function manualTimers(): Timers & { run(): void; pending: number } {
  let queued: (() => void)[] = []
  return {
    set(callback) {
      queued.push(callback)
      return callback
    },
    clear(handle) {
      queued = queued.filter((c) => c !== handle)
    },
    run() {
      const now = queued
      queued = []
      for (const callback of now) callback()
    },
    get pending() {
      return queued.length
    },
  }
}

function fakeApi() {
  let revision = 1
  const manifest: Manifest = { site: 'hall', floors: [{ id: 'A1', sources: [] }] }
  const api = {
    openDraft: vi.fn<EditorApi['openDraft']>(async () => draft(`2.${revision}`, manifest)),
    fetchSketch: vi.fn<EditorApi['fetchSketch']>(async () => ({
      data: structuredClone(SKETCH),
      etag: `2.${revision}`,
    })),
    saveSketch: vi.fn<EditorApi['saveSketch']>(async (_slug, _floor, _sketch, etag) => {
      if (etag && etag !== `2.${revision}`) throw new ApiError(412, 'the draft changed')
      revision++
      return draft(`2.${revision}`, manifest)
    }),
    // As the server's edit_floor: the sketch and the floor's `suppress` in one revision.
    editFloor: vi.fn<EditorApi['editFloor']>(async (_slug, _floor, edit, etag) => {
      if (etag && etag !== `2.${revision}`) throw new ApiError(412, 'the draft changed')
      revision++
      const floors = (manifest?.floors ?? []) as { id: string; suppress?: string[] }[]
      const floor = floors.find((f) => f.id === 'A1')!
      const hidden = new Set(floor.suppress ?? [])
      for (const id of edit.hide ?? []) hidden.add(id)
      for (const id of edit.show ?? []) hidden.delete(id)
      floor.suppress = [...hidden].sort()
      const changed = { added: [], changed: [], removed: [], hidden: [], shown: [] }
      return { draft: draft(`2.${revision}`, manifest), ...changed }
    }),
    previewFloor: vi.fn<EditorApi['previewFloor']>(async () => preview(['cad-wall', 'z1'])),
    checkDraft: vi.fn<EditorApi['checkDraft']>(async () => ({ issues: [], ok: true })),
    publishMap: vi.fn<EditorApi['publishMap']>(async () => ({}) as never),
  }
  return { api, bump: () => revision++ }
}

async function opened(api: EditorApi, timers = manualTimers()) {
  const session = new EditorSession('hall', 'A1', api, timers)
  let history: History | null = null
  session.on('loaded', ({ model }) => {
    history = new History(model)
    session.attach(history)
  })
  await session.load()
  return { session, history: history! as History, timers }
}

describe('editor session', () => {
  it('loads the sketch and the drawings without the sketch’s own primitives', async () => {
    const { api } = fakeApi()
    const { session } = await opened(api)

    expect(session.model.ids()).toEqual(['z1'])
    expect(session.etag).toBe('2.1')
    expect(session.base?.primitives.map((p) => p.id)).toEqual(['cad-wall'])
    expect(session.preview?.report.warnings).toEqual(['layer x: 1 skipped'])
  })

  it('leaves out of the drawings what the sketch’s doors cut: wall pieces, lintels, sills', async () => {
    const { api } = fakeApi()
    api.previewFloor.mockImplementation(async () =>
      preview(['cad-wall', 'cad-wall:2', 'z1', 'z1:2', 'z1:lintel', 'z1:sill:2', 'z10:2']),
    )
    const { session } = await opened(api)

    // `z10:2` comes from no sketch item (only `z1` is one): a drawing.
    expect(session.base?.primitives.map((p) => p.id)).toEqual(['cad-wall', 'cad-wall:2', 'z10:2'])
  })

  it('keeps what is drawn on another floor, whatever its id (ADR-0064)', async () => {
    const { api } = fakeApi()
    const scene = preview(['cad-wall', 'z1', 'z1:shaft', 'z1:door'])
    // Stairs `z1` of the floor below go through this floor: their void, and a shaft's
    // walls and door, say so; this floor's own `z1` is another item.
    for (const primitive of scene.scene.primitives.slice(1, 3))
      (primitive as { properties: object }).properties = { from: 'A0' }
    scene.scene.primitives[3]!.properties = { from: 'A1' }
    api.previewFloor.mockImplementation(async () => scene)
    const { session } = await opened(api)

    expect(session.base?.primitives.map((p) => p.id)).toEqual(['cad-wall', 'z1', 'z1:shaft'])
  })

  it('saves shortly after a change, with the ETag, and refreshes the preview', async () => {
    const { api } = fakeApi()
    const { session, history, timers } = await opened(api)

    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    expect(session.state).toBe('unsaved')
    expect(timers.pending).toBe(1)
    timers.run()
    await vi.waitFor(() => expect(session.state).toBe('saved'))

    expect(api.saveSketch).toHaveBeenCalledTimes(1)
    expect(api.saveSketch.mock.calls[0]![3]).toBe('2.1')
    expect(session.etag).toBe('2.2')
    expect(history.dirty).toBe(false)
    expect(api.previewFloor).toHaveBeenCalledTimes(2)
  })

  it('stops at a conflict and lets the editor reload or overwrite', async () => {
    const { api, bump } = fakeApi()
    const { session, history } = await opened(api)
    bump() // someone else saved

    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    await session.save()
    expect(session.state).toBe('conflict')
    expect(session.error).toMatch(/someone else changed/i)
    // No autosave until the editor decides.
    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    expect(session.state).toBe('conflict')

    await session.save(true) // overwrite: without If-Match
    expect(api.saveSketch.mock.calls[api.saveSketch.mock.calls.length - 1]![3]).toBeNull()
    expect(session.state).toBe('saved')

    bump()
    await session.reload()
    expect(session.state).toBe('saved')
    expect(session.etag).toBe('2.4')
  })

  it('keeps edits made while saving, and saves them next', async () => {
    let release: () => void = () => {}
    const { api } = fakeApi()
    const save = api.saveSketch.getMockImplementation()!
    api.saveSketch.mockImplementationOnce(
      (...args: Parameters<EditorApi['saveSketch']>) =>
        new Promise((resolve) => {
          release = () => resolve(save(...args))
        }),
    )
    const { session, history, timers } = await opened(api)

    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    const saving = session.save()
    history.execute(commands.translate(session.model, ['z1'], 1, 0)) // while saving
    release()
    await saving

    expect(session.state).toBe('unsaved')
    expect(history.dirty).toBe(true)
    timers.run()
    await vi.waitFor(() => expect(session.state).toBe('saved'))
    expect(api.saveSketch).toHaveBeenCalledTimes(2)
  })

  it('knows the server has the snapshot even when an undo came back meanwhile', async () => {
    let release: () => void = () => {}
    const { api } = fakeApi()
    const save = api.saveSketch.getMockImplementation()!
    api.saveSketch.mockImplementationOnce(
      (...args: Parameters<EditorApi['saveSketch']>) =>
        new Promise((resolve) => {
          release = () => resolve(save(...args))
        }),
    )
    const { session, history, timers } = await opened(api)

    history.execute(commands.translate(session.model, ['z1'], 1, 0)) // S1, saved next
    const saving = session.save()
    history.undo() // back to what was loaded, while the server takes S1
    release()
    await saving

    expect(history.dirty).toBe(true) // the server has S1, the editor shows S0
    expect(session.state).toBe('unsaved')
    timers.run()
    await vi.waitFor(() => expect(api.saveSketch).toHaveBeenCalledTimes(2))
    const second = api.saveSketch.mock.calls[1]![2]
    expect((second.features![0]!.geometry.coordinates as number[][][])[0]![0]).toEqual([0, 0])
  })

  it('saves before publishing and refuses to publish over a conflict', async () => {
    const { api, bump } = fakeApi()
    const { session, history } = await opened(api)

    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    await session.publish()
    expect(api.saveSketch).toHaveBeenCalledTimes(1)
    expect(api.publishMap).toHaveBeenCalledTimes(1)

    bump()
    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    await expect(session.publish()).rejects.toThrow(/someone else/i)
    expect(api.publishMap).toHaveBeenCalledTimes(1)
  })
})

describe('the live look of the sketch', () => {
  it('follows the built-in generators', () => {
    const model = SketchModel.from({
      type: 'FeatureCollection',
      features: [
        {
          type: 'Feature',
          geometry: rectangle([0, 0], [4, 3]),
          properties: { layer: 'zone:danger', generator: 'zone', id: 'z', type: 'danger' },
        },
        {
          type: 'Feature',
          geometry: {
            type: 'LineString',
            coordinates: [
              [0, 0],
              [5, 0],
            ],
          },
          properties: { layer: 'walls', generator: 'wall', id: 'w', thickness: 0.3 },
        },
        {
          type: 'Feature',
          geometry: { type: 'Point', coordinates: [1, 1] },
          properties: {
            layer: 'fixtures',
            generator: 'fixture',
            id: 'f',
            widget: 'extinguisher',
            rotation: 90,
          },
        },
        {
          type: 'Feature',
          geometry: rectangle([0, 0], [1, 1]),
          properties: { layer: 'notes', generator: 'ignore', id: 'n' },
        },
      ],
    })

    const primitives = sketchPrimitives(model, 'A1')

    expect(primitives.map((p) => [p.id, p.type, p.kind, p.draw_order])).toEqual([
      ['z', 'polygon', 'zone', 10],
      ['w', 'polyline', 'wall', 30],
      ['f', 'model', 'fixture', 40],
    ])
    expect(primitives[0]!.style).toMatchObject({ fill: '#e24b4a', opacity: 0.3 })
    expect(primitives[1]).toMatchObject({ width: 0.3 })
    expect(primitives[2]).toMatchObject({ ref: 'widget:extinguisher' })
  })
})

describe('corrections to the drawings', () => {
  it('hides elements and shows them again with the sketch, in one request with the ETag', async () => {
    const { api } = fakeApi()
    const { session } = await opened(api)

    expect(await session.suppress(['cad-wall'])).toBe(true)
    expect(session.hidden).toEqual(['cad-wall'])
    const [, , edit, etag] = api.editFloor.mock.calls[0]!
    expect(edit).toMatchObject({ hide: ['cad-wall'] })
    expect(edit.sketch?.features?.map((f) => f.properties.id)).toEqual(['z1'])
    expect(etag).toBe('2.1')
    expect(session.etag).toBe('2.2')
    await session.suppress(['cad-wall'], false)
    expect(session.hidden).toEqual([])
  })

  it('converts an element: into the sketch with its id, then hidden', async () => {
    const { api } = fakeApi()
    const { session, history } = await opened(api)
    const item = {
      id: 'cad-zone',
      geometry: rectangle([5, 5], [8, 8]),
      properties: { layer: 'ZONE-X', generator: 'zone', type: 'storage' },
    }

    expect(await session.convert(item)).toBe(true)

    // One request: the item in the sketch and its original hidden, one revision.
    expect(api.saveSketch).not.toHaveBeenCalled()
    expect(api.editFloor).toHaveBeenCalledTimes(1)
    const edit = api.editFloor.mock.calls[0]![2]
    expect(edit.sketch?.features?.map((f) => f.properties.id)).toEqual(['z1', 'cad-zone'])
    expect(edit.hide).toEqual(['cad-zone'])
    expect(session.etag).toBe('2.2')
    expect(session.hidden).toEqual(['cad-zone'])
    expect(history.undoLabels[0]).toBe('Convert to sketch')
    expect(await session.convert(item)).toBe(false) // already in the sketch
  })

  it('converts several elements in one step; undone, they show again, redone, hidden', async () => {
    const { api } = fakeApi()
    const { session, history } = await opened(api)
    const items = ['cad-a', 'cad-b'].map((id, i) => ({
      id,
      geometry: rectangle([i * 10, 0], [i * 10 + 5, 5]),
      properties: { layer: 'zone:storage', generator: 'zone', type: 'storage' },
    }))

    expect(await session.convertMany(items, 'Convert to zones')).toBe(2)
    expect(session.hidden).toEqual(['cad-a', 'cad-b'])
    expect(history.undoLabels[0]).toBe('Convert to zones')

    history.undo()
    await session.settled()
    expect(session.model.get('cad-a')).toBeUndefined()
    expect(session.hidden).toEqual([]) // the drawing's elements are back

    history.redo()
    await session.settled()
    expect(session.model.get('cad-b')).toBeDefined()
    expect(session.hidden).toEqual(['cad-a', 'cad-b'])
  })

  it('hides the lines walls were made of, and shows them again when they go', async () => {
    const { api } = fakeApi()
    const { session, history } = await opened(api)
    const wall = {
      id: 'cad-a..cad-b',
      geometry: {
        type: 'LineString',
        coordinates: [
          [0, 0.1],
          [10, 0.1],
        ],
      },
      properties: { layer: 'walls', generator: 'wall', thickness: 0.2, join: true },
    } as unknown as EditorItem

    expect(await session.convertMany([wall], 'Convert to walls', ['cad-a', 'cad-b'])).toBe(1)
    expect(session.hidden).toEqual(['cad-a', 'cad-b'])

    history.undo()
    await session.settled()
    expect(session.hidden).toEqual([]) // both lines back, with no wall made of them
  })

  it('stops at a conflict on hiding too', async () => {
    const { api, bump } = fakeApi()
    const { session } = await opened(api)
    bump()

    expect(await session.suppress(['cad-wall'])).toBe(false)
    expect(session.state).toBe('conflict')
  })
})

describe('following the draft', () => {
  const change = (etag: string | null, via: string | null = 'mcp') => ({
    type: 'draft' as const,
    map: 'hall',
    change: 'edited' as const,
    etag,
    by: 'Tracer',
    via,
    at: '2026-10-20T09:00:00Z',
    elements: null,
    agent: null,
  })

  it('leaves the draft alone while an agent is at work on it', async () => {
    const { api } = fakeApi()
    const { session, history } = await opened(api)
    session.lock(true)
    expect(history.execute(commands.translate(session.model, ['z1'], 1, 0))).toBe(false)
    expect(history.dirty).toBe(false)
    expect(await session.followed({ ...change('2.1'), change: 'agent' })).toBe('own')
    session.lock(false)
    expect(history.execute(commands.translate(session.model, ['z1'], 1, 0))).toBe(true)
  })

  it('takes its own saves for its own, and loads again what someone else changed', async () => {
    const { api, bump } = fakeApi()
    const { session, history } = await opened(api)
    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    await session.save()
    expect(await session.followed(change('2.2'))).toBe('own')

    bump() // an agent's change: 2.3
    expect(await session.followed(change('2.3'))).toBe('reloaded')
    expect(api.openDraft).toHaveBeenCalledTimes(2)
    expect(session.etag).toBe('2.3')
  })

  it('outlines a revision an earlier message loaded already', async () => {
    const { api, bump } = fakeApi()
    const { session } = await opened(api)
    bump() // an agent's change: 2.2, and right after it 2.3
    bump()
    expect(await session.followed(change('2.2'))).toBe('reloaded') // the draft as 2.3
    expect(await session.followed(change('2.3'))).toBe('loaded')
    expect(api.openDraft).toHaveBeenCalledTimes(2)
    expect(await session.followed({ ...change('2.3'), change: 'current' })).toBe('own')
  })

  it('loads one revision at a time for close messages, the elements before the floor', async () => {
    const { api, bump } = fakeApi()
    const { session } = await opened(api)
    let built!: () => void
    api.previewFloor.mockImplementationOnce(async () => {
      await new Promise<void>((resolve) => (built = resolve))
      return preview(['cad-wall', 'z1'])
    })
    bump()
    const first = session.followed(change('2.2'))
    bump() // its message comes while the first is loading
    const second = session.followed(change('2.3'))
    // Both answered before the floor is built again: the page outlines what changed at once.
    expect([await first, await second]).toEqual(['reloaded', 'loaded'])
    expect(session.etag).toBe('2.3')
    expect(api.openDraft).toHaveBeenCalledTimes(2) // opened, then once for both
    built()
    await session.previewed()
    expect(api.previewFloor).toHaveBeenCalledTimes(2)
  })

  it("takes a drawing it uploads for its own, though the upload's message comes first", async () => {
    const { api, bump } = fakeApi()
    const { session } = await opened(api)
    let answer!: (made: DraftInfo) => void
    const uploading = session.adopt(new Promise<DraftInfo>((resolve) => (answer = resolve)))
    bump() // the upload: 2.2, whose message beats its answer
    const followed = session.followed(change('2.2'))
    answer(draft('2.2'))
    await uploading
    expect(await followed).toBe('own')
    expect(api.openDraft).toHaveBeenCalledTimes(1) // when opened: nothing loaded again
  })

  it('keeps unsaved changes, stops saving, and says who changed the draft', async () => {
    const { api, bump } = fakeApi()
    const { session, history, timers } = await opened(api)
    history.execute(commands.translate(session.model, ['z1'], 1, 0))
    bump()

    expect(await session.followed(change('2.2'))).toBe('kept')
    expect(session.state).toBe('conflict')
    expect(session.error).toBe(
      'Tracer (an agent, through MCP) changed this draft since you opened it.',
    )
    expect(timers.pending).toBe(0) // nothing saved over the agent's change
    expect(history.dirty).toBe(true) // the change is still there, unsaved
  })

  it("says the editor's agent acts for the person who talks with it", () => {
    expect(changedBy(change('2.2', 'agent'))).toBe('Tracer, through the agent,')
    expect(changedBy(change('2.2', null))).toBe('Tracer')
  })
})

describe('publishing from the editor', () => {
  it('checks first: errors stop it, warnings need a confirmation', async () => {
    const { api } = fakeApi()
    const { session } = await opened(api)
    const warning: Issue = {
      code: 'zones-overlap',
      severity: 'warning',
      floor: 'A1',
      phrase: null,
      ids: ['a', 'b'],
      layer: null,
      message: 'overlap',
    }
    const error: Issue = { ...warning, code: 'zone-taken', severity: 'error', ids: ['a'] }

    api.checkDraft.mockResolvedValueOnce({ issues: [error, warning], ok: false })
    expect(await session.publish()).toBeNull()
    expect(session.check?.issues).toHaveLength(2)

    api.checkDraft.mockResolvedValueOnce({ issues: [warning], ok: true })
    const confirm = vi.fn<(warnings: number) => boolean>(() => false)
    expect(await session.publish(confirm)).toBeNull()
    expect(confirm).toHaveBeenCalledWith(1)

    api.checkDraft.mockResolvedValueOnce({ issues: [warning], ok: true })
    await session.publish(() => true)
    expect(api.publishMap).toHaveBeenCalledTimes(1)
  })
})
