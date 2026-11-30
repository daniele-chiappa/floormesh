import * as THREE from 'three/webgpu'
import { describe, expect, it, vi } from 'vitest'

import type { WidgetInfo } from '@floormesh/contracts'

import { WidgetLibrary, type WidgetMesh } from '../widgets'

/** A binary glTF with one triangle `height` high: positions, vertex colours and parts. */
function glb(height: number): ArrayBuffer {
  const floats = new Float32Array([
    0,
    0,
    0,
    1,
    0,
    0,
    0,
    height,
    0,
    1,
    1,
    1,
    1,
    1,
    1,
    1,
    1,
    1,
    0,
    0,
    0,
  ])
  const json = {
    asset: { version: '2.0' },
    buffers: [{ byteLength: floats.byteLength }],
    bufferViews: [
      { buffer: 0, byteOffset: 0, byteLength: 36 },
      { buffer: 0, byteOffset: 36, byteLength: 36 },
      { buffer: 0, byteOffset: 72, byteLength: 12 },
    ],
    accessors: [
      {
        bufferView: 0,
        componentType: 5126,
        count: 3,
        type: 'VEC3',
        min: [0, 0, 0],
        max: [1, height, 0],
      },
      { bufferView: 1, componentType: 5126, count: 3, type: 'VEC3' },
      { bufferView: 2, componentType: 5126, count: 3, type: 'SCALAR' },
    ],
    meshes: [{ primitives: [{ attributes: { POSITION: 0, COLOR_0: 1, _PART: 2 } }] }],
    nodes: [{ mesh: 0 }],
    scenes: [{ nodes: [0] }],
    scene: 0,
  }
  let text = JSON.stringify(json)
  while (text.length % 4) text += ' '
  const jsonBytes = new TextEncoder().encode(text)
  const total = 12 + 8 + jsonBytes.length + 8 + floats.byteLength
  const out = new ArrayBuffer(total)
  const view = new DataView(out)
  view.setUint32(0, 0x46546c67, true) // glTF
  view.setUint32(4, 2, true)
  view.setUint32(8, total, true)
  view.setUint32(12, jsonBytes.length, true)
  view.setUint32(16, 0x4e4f534a, true) // JSON
  new Uint8Array(out, 20, jsonBytes.length).set(jsonBytes)
  const at = 20 + jsonBytes.length
  view.setUint32(at, floats.byteLength, true)
  view.setUint32(at + 4, 0x004e4942, true) // BIN
  new Uint8Array(out, at + 8).set(new Uint8Array(floats.buffer))
  return out
}

function info(base: string): WidgetInfo {
  return {
    id: 'crate',
    version: '0.1.0',
    name: 'Crate',
    match: { kind: 'crate', tags_any: [], where: null },
    parts: ['body'],
    spec: { base: { view2d: { icon: 'icon.svg', size: [1, 1] } } } as WidgetInfo['spec'],
    meshes: {
      'icon.svg': `${base}/meshes/icon.svg.glb?v=1`,
      fallback: `${base}/meshes/fallback.glb?v=1`,
    },
    assets: {},
  }
}

function mesh(): WidgetMesh {
  return { geometry: new THREE.BufferGeometry(), size: [1, 1] }
}

const VARIANT = 'fallback-0123456789abcdef'

describe('procedural variants', () => {
  it('are fetched on first use, next to the other meshes, the widget’s own model until then', async () => {
    const fetcher = vi.fn<typeof fetch>(async () => new Response(glb(2.5)))
    const own = mesh()
    const library = WidgetLibrary.from(
      [info('/api/widgets/crate/draft')],
      { 'crate/fallback': own, 'crate/icon.svg': mesh() },
      {},
      fetcher,
    )
    const arrived = new Promise<string>((resolve) => library.watch(resolve))

    expect(library.model('crate', VARIANT)?.mesh).toBe(own)
    expect(library.model('crate', VARIANT)?.mesh).toBe(own)
    expect(fetcher).toHaveBeenCalledTimes(1) // once, however often it is asked for
    expect(fetcher).toHaveBeenCalledWith(`/api/widgets/crate/draft/meshes/${VARIANT}.glb?v=1`)
    expect(await arrived).toBe('crate')

    const variant = library.model('crate', VARIANT)
    expect(variant?.id).toBe(`crate/${VARIANT}`)
    variant!.mesh.geometry.computeBoundingBox()
    expect(variant!.mesh.geometry.boundingBox!.max.y).toBeCloseTo(2.5)
  })

  it('that the server forgot leave the widget’s own model; models are never icons', async () => {
    const fetcher = vi.fn<typeof fetch>(async () => new Response('', { status: 404 }))
    const own = mesh()
    const library = WidgetLibrary.from(
      [info('/api/widgets/crate')],
      { 'crate/fallback': own, 'crate/icon.svg': mesh() },
      {},
      fetcher,
    )
    const listener = vi.fn<(widget: string) => void>()
    library.watch(listener)

    expect(library.model('crate', VARIANT)?.mesh).toBe(own)
    await vi.waitFor(() => expect(fetcher).toHaveBeenCalled())
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(listener).not.toHaveBeenCalled()
    expect(library.model('crate', VARIANT)?.mesh).toBe(own)
    expect(library.model('crate', 'model.glb')).toBeUndefined() // not the icon, unlike mesh()
    expect(library.mesh('crate', 'model.glb')?.id).toBe('crate/icon.svg')
  })
})
