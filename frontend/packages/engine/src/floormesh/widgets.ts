/**
 * Widget packages on the client: definitions, meshes and files, all preloaded.
 *
 * Every mesh of every widget (icons, models, fallbacks) and every file
 * (templates, badges) is fetched up front (spec §9.3), so that a state change
 * never waits for a download. Meshes keep only what the part material reads:
 * positions, linear vertex colours (`color`, from glTF `COLOR_0`) and the part
 * index (`_part`, from `_PART`; -1 for no part).
 *
 * Procedural models with an entity's own parameters (`fallback-<digest>`,
 * ADR-0022) are the exception: there can be many, so each is fetched when an
 * entity first needs it, and until then the widget's own `fallback` stands in.
 */

import * as THREE from 'three/webgpu'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js'

import type { WidgetInfo } from '@floormesh/contracts'
import { texts } from './texts'

export interface WidgetMesh {
  geometry: THREE.BufferGeometry
  /** The icon's size when it was baked (the widget's base `view2d.size`), metres. */
  size: [number, number]
}

export interface LoadOptions {
  /** Prefix for the API's URLs, e.g. `https://floormesh.example.com`; same origin by default. */
  baseUrl?: string
  fetch?: typeof fetch
}

const GENERIC = 'generic'
/** Names of procedural models with other parameters than their widget's (ADR-0022). */
const VARIANT = /^fallback-[0-9a-f]{16}$/

export class WidgetLibrary {
  private readonly pending = new Set<string>()
  private readonly watchers = new Set<(widget: string) => void>()

  private constructor(
    private readonly widgets: Map<string, WidgetInfo>,
    private readonly meshes: Map<string, WidgetMesh>,
    private readonly files: Map<string, string>,
    readonly baseUrl: string,
    private readonly fetcher: typeof fetch = (...args) => fetch(...args),
  ) {}

  static async load(options: LoadOptions = {}): Promise<WidgetLibrary> {
    const baseUrl = options.baseUrl ?? ''
    const get = options.fetch ?? fetch.bind(globalThis)
    const response = await get(`${baseUrl}/api/widgets`)
    if (!response.ok) throw new Error(`cannot list widgets: HTTP ${response.status}`)
    return WidgetLibrary.loadInfos((await response.json()) as WidgetInfo[], options)
  }

  /** A library of these widgets, with their meshes and files (e.g. a draft in the studio). */
  static async loadInfos(infos: WidgetInfo[], options: LoadOptions = {}): Promise<WidgetLibrary> {
    const baseUrl = options.baseUrl ?? ''
    const get = options.fetch ?? fetch.bind(globalThis)
    const loader = new GLTFLoader()
    const meshes = new Map<string, WidgetMesh>()
    const files = new Map<string, string>()
    await Promise.all(
      infos.flatMap((info) => [
        ...Object.entries(info.meshes).map(async ([name, url]) => {
          if (!url) return
          const data = await (await get(`${baseUrl}${url}`)).arrayBuffer()
          meshes.set(key(info.id, name), {
            geometry: await parseMesh(loader, data),
            size: baseSize(info),
          })
        }),
        ...Object.entries(info.assets).map(async ([name, url]) => {
          if (!url) return
          files.set(key(info.id, name), await (await get(`${baseUrl}${url}`)).text())
        }),
      ]),
    )
    return new WidgetLibrary(new Map(infos.map((i) => [i.id, i])), meshes, files, baseUrl, get)
  }

  /** A library from already-loaded parts (tests, embedding). */
  static from(
    infos: WidgetInfo[],
    meshes: Record<string, WidgetMesh>,
    files: Record<string, string> = {},
    fetcher?: typeof fetch,
  ): WidgetLibrary {
    return new WidgetLibrary(
      new Map(infos.map((i) => [i.id, i])),
      new Map(Object.entries(meshes)),
      new Map(Object.entries(files)),
      '',
      fetcher,
    )
  }

  /** Be told when a procedural variant of a widget has arrived; returns how to stop. */
  watch(listener: (widget: string) => void): () => void {
    this.watchers.add(listener)
    return () => this.watchers.delete(listener)
  }

  get ids(): string[] {
    return [...this.widgets.keys()]
  }

  info(widget: string): WidgetInfo | undefined {
    return this.widgets.get(widget) ?? this.widgets.get(GENERIC)
  }

  /** Part names in widget order: the palette's slots. */
  parts(widget: string): string[] {
    return this.info(widget)?.parts ?? []
  }

  /** The mesh of an icon (or model); the widget's base icon when that one is missing. */
  mesh(widget: string, name: string): { id: string; mesh: WidgetMesh } | undefined {
    const info = this.info(widget)
    if (!info) return undefined
    const exact = this.meshes.get(key(info.id, name))
    if (exact) return { id: key(info.id, name), mesh: exact }
    const base = info.spec.base.view2d?.icon
    const fallback = base ? this.meshes.get(key(info.id, base)) : undefined
    return fallback && base ? { id: key(info.id, base), mesh: fallback } : undefined
  }

  /**
   * A widget's 3D model by name, never its icon: an uploaded model, `fallback`,
   * or a procedural variant, fetched on first use (the widget's `fallback` until it arrives).
   */
  model(widget: string, name: string): { id: string; mesh: WidgetMesh } | undefined {
    const info = this.info(widget)
    if (!info) return undefined
    const exact = this.meshes.get(key(info.id, name))
    if (exact) return { id: key(info.id, name), mesh: exact }
    if (VARIANT.test(name)) {
      this.fetchVariant(info, name)
      const own = this.meshes.get(key(info.id, 'fallback'))
      return own ? { id: key(info.id, 'fallback'), mesh: own } : undefined
    }
    return undefined
  }

  private fetchVariant(info: WidgetInfo, name: string): void {
    const id = key(info.id, name)
    if (this.pending.has(id)) return
    // Served next to the widget's other meshes (published, or its draft in the studio).
    const sibling = Object.values(info.meshes).find(
      (url) => url && /\/meshes\/[^/]+\.glb/.test(url),
    )
    if (!sibling) return
    this.pending.add(id)
    const url = sibling.replace(/\/meshes\/[^/?]+\.glb/, `/meshes/${name}.glb`)
    void (async () => {
      try {
        const response = await this.fetcher(`${this.baseUrl}${url}`)
        if (!response.ok) return // forgotten by the server: the widget's own model stays
        const geometry = await parseMesh(new GLTFLoader(), await response.arrayBuffer())
        this.meshes.set(id, { geometry, size: baseSize(info) })
        for (const listener of this.watchers) listener(info.id)
      } catch {
        // a variant that fails to load leaves the widget's own model
      }
    })()
  }

  /** A template or badge file's content. */
  file(widget: string, name: string): string | undefined {
    const info = this.info(widget)
    return info ? this.files.get(key(info.id, name)) : undefined
  }

  /** The URL of a widget file (for `<img src>` of badges). */
  fileUrl(widget: string, name: string): string | undefined {
    const url = this.info(widget)?.assets[name]
    return url ? `${this.baseUrl}${url}` : undefined
  }
}

function key(widget: string, name: string): string {
  return `${widget}/${name}`
}

function baseSize(info: WidgetInfo): [number, number] {
  const size = info.spec.base.view2d?.size
  return size ? [size[0], size[1]] : [1, 1]
}

/** One geometry with `position`, `color` (vec3, linear) and `_part`, from a `.glb`. */
export async function parseMesh(
  loader: GLTFLoader,
  data: ArrayBuffer,
): Promise<THREE.BufferGeometry> {
  const gltf = await loader.parseAsync(data, '')
  gltf.scene.updateMatrixWorld(true)
  const pieces: THREE.BufferGeometry[] = []
  gltf.scene.traverse((object) => {
    if (object instanceof THREE.Mesh) {
      pieces.push(normalizeGeometry(object.geometry as THREE.BufferGeometry, object.matrixWorld))
    }
  })
  if (!pieces.length) throw new Error(texts().meshEmpty())
  const merged = pieces.length === 1 ? pieces[0] : mergeGeometries(pieces)
  if (!merged) throw new Error(texts().meshMixed())
  return merged
}

export function normalizeGeometry(
  source: THREE.BufferGeometry,
  matrix?: THREE.Matrix4,
): THREE.BufferGeometry {
  const geometry = (source.index ? source.toNonIndexed() : source.clone()) as THREE.BufferGeometry
  if (matrix) geometry.applyMatrix4(matrix)
  const count = geometry.getAttribute('position').count
  const colors = new Float32Array(count * 3)
  const color = geometry.getAttribute('color') as THREE.BufferAttribute | undefined
  for (let i = 0; i < count; i++) {
    colors[i * 3] = color ? color.getX(i) : 0.5
    colors[i * 3 + 1] = color ? color.getY(i) : 0.5
    colors[i * 3 + 2] = color ? color.getZ(i) : 0.5
  }
  const parts = new Float32Array(count).fill(-1)
  const part = geometry.getAttribute('_part') as THREE.BufferAttribute | undefined
  if (part) for (let i = 0; i < count; i++) parts[i] = part.getX(i)
  const clean = new THREE.BufferGeometry()
  clean.setAttribute('position', geometry.getAttribute('position'))
  clean.setAttribute('color', new THREE.BufferAttribute(colors, 3))
  clean.setAttribute('_part', new THREE.BufferAttribute(parts, 1))
  return clean
}
