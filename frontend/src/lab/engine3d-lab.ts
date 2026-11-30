/**
 * 3D lab: the spikes behind the 3D rendering decisions (ADR-0019), kept as a
 * development page. Served by Vite at `/lab/engine3d.html` (sign in first):
 *
 *   ?map=demo-plant&floor=A1   the floor scene, as the engine draws it in 3D
 *   &count=500                 AGVs (the agv-generic fallback), instanced
 *   &shadows=1                 a directional light's shadow map
 *   &webgl=1                   force WebGL2
 *
 * It measures frame times and checks, in `window.spike`: lit part materials
 * with per-part offsets (bindings), OrbitControls and TransformControls on
 * WebGPURenderer, raycasting instanced meshes against oriented boxes, and
 * label occlusion by raycasting the static scene.
 */

import * as THREE from 'three/webgpu'
import {
  attribute,
  float,
  instanceIndex,
  int,
  ivec2,
  max,
  positionLocal,
  select,
  textureLoad,
  vec3,
} from 'three/tsl'
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { TransformControls } from 'three/addons/controls/TransformControls.js'
import { CSS2DObject, CSS2DRenderer } from 'three/addons/renderers/CSS2DRenderer.js'

import { createPrimitiveRenderer, WidgetLibrary } from '@floormesh/engine'
import type { FloorScene } from '@floormesh/contracts'

const params = new URLSearchParams(location.search)
const status = document.querySelector<HTMLDivElement>('#status')!
const stage = document.querySelector<HTMLDivElement>('#stage')!
const report: Record<string, unknown> = {}
;(window as unknown as { spike: Record<string, unknown> }).spike = report

function log(key: string, value: unknown): void {
  report[key] = value
  status.textContent = Object.entries(report)
    .map(([k, v]) => `${k}: ${typeof v === 'string' ? v : JSON.stringify(v)}`)
    .join('\n')
}

async function main(): Promise<void> {
  const map = params.get('map') ?? 'demo-plant'
  const floor = params.get('floor') ?? 'A1'
  const count = Number(params.get('count') ?? 500)
  const shadows = params.get('shadows') === '1'

  const renderer = new THREE.WebGPURenderer({ antialias: true, forceWebGL: params.has('webgl') })
  await renderer.init()
  renderer.setPixelRatio(devicePixelRatio)
  renderer.setSize(stage.clientWidth, stage.clientHeight)
  renderer.shadowMap.enabled = shadows
  stage.append(renderer.domElement)
  const backend = (renderer.backend as { isWebGPUBackend?: boolean }).isWebGPUBackend
    ? 'webgpu'
    : 'webgl2'
  log('backend', backend)

  const labels = new CSS2DRenderer()
  labels.setSize(stage.clientWidth, stage.clientHeight)
  Object.assign(labels.domElement.style, {
    position: 'absolute',
    inset: '0',
    pointerEvents: 'none',
  })
  stage.append(labels.domElement)

  const scene = new THREE.Scene()
  scene.background = new THREE.Color('#f4f5f7')
  scene.add(new THREE.HemisphereLight('#ffffff', '#8a8f98', 1.6))
  const sun = new THREE.DirectionalLight('#ffffff', 1.4)
  sun.position.set(20, 40, 10)
  sun.castShadow = shadows
  sun.shadow.mapSize.set(2048, 2048)
  Object.assign(sun.shadow.camera, { left: -40, right: 40, top: 40, bottom: -40, far: 120 })
  scene.add(sun)

  // (e) the floor scene as volumes, by the engine's 3D primitive renderer.
  const floorScene = (await (
    await fetch(`/api/maps/${map}/floors/${floor}/scene.json`)
  ).json()) as FloorScene
  const widgets = await WidgetLibrary.load().catch(() => WidgetLibrary.from([], {}))
  const layer = createPrimitiveRenderer('3d', widgets).build(floorScene)
  scene.add(layer.group)
  const statics: THREE.Mesh[] = []
  layer.group.traverse((o) => {
    if (o instanceof THREE.Mesh && !(o instanceof THREE.InstancedMesh) && o.castShadow)
      statics.push(o)
    if (o instanceof THREE.Mesh) o.castShadow &&= shadows
  })
  log('primitives', { drawn: layer.group.children.length, skipped: layer.skipped.length })

  // (c) AGVs: the fallback model, instanced, lit part material with a per-part offset texture.
  const loader = new GLTFLoader()
  const glb = await (await fetch('/api/widgets/agv-generic/meshes/fallback.glb')).arrayBuffer()
  const gltf = await loader.parseAsync(glb, '')
  let geometry: THREE.BufferGeometry | null = null
  gltf.scene.traverse((o) => {
    if (!geometry && o instanceof THREE.Mesh)
      geometry = (o.geometry as THREE.BufferGeometry).clone()
  })
  const model = geometry!
  if (model.getAttribute('_part') === undefined && model.getAttribute('_PART'))
    model.setAttribute('_part', model.getAttribute('_PART'))
  model.computeVertexNormals()
  model.computeBoundingBox()
  const PARTS = 16
  const offsets = new Float32Array(PARTS * count * 4)
  const offsetTexture = new THREE.DataTexture(
    offsets,
    PARTS,
    count,
    THREE.RGBAFormat,
    THREE.FloatType,
  )
  offsetTexture.needsUpdate = true
  const part = attribute<'float'>('_part', 'float')
  const texel = textureLoad(offsetTexture, ivec2(int(max(part, float(0))), int(instanceIndex)))
  const material = new THREE.MeshStandardNodeMaterial({ roughness: 0.7 })
  material.colorNode = attribute<'vec3'>('color', 'vec3')
  material.positionNode = positionLocal.add(
    select(part.greaterThanEqual(0), texel.xyz, vec3(0, 0, 0)),
  )
  const agvs = new THREE.InstancedMesh(model, material, count)
  agvs.castShadow = shadows
  const matrix = new THREE.Matrix4()
  const spots: THREE.Vector3[] = []
  for (let i = 0; i < count; i++) {
    const x = 6 + (i % 25) * 1.9
    const y = 4 + Math.floor(i / 25) * 1.2
    spots.push(new THREE.Vector3(x, 0, -y))
    agvs.setMatrixAt(i, matrix.makeTranslation(x, 0, -y))
    // the fork part (index 3 in agv-generic: body, beacon, fork, battery) rises by i % 5 * 5 cm
    offsets[(i * PARTS + 2) * 4 + 1] = (i % 5) * 0.05
  }
  offsetTexture.needsUpdate = true
  scene.add(agvs)
  log('instances', count)

  // (b) cameras and controls
  const camera = new THREE.PerspectiveCamera(45, stage.clientWidth / stage.clientHeight, 0.1, 500)
  camera.position.set(30, 35, 25)
  const orbit = new OrbitControls(camera, renderer.domElement)
  orbit.target.set(30, 0, -15)
  orbit.update()
  const transform = new TransformControls(camera, renderer.domElement)
  const handle = new THREE.Object3D()
  handle.position.set(30, 0, -15)
  scene.add(handle)
  transform.attach(handle)
  scene.add(transform.getHelper())
  transform.addEventListener(
    'dragging-changed',
    (e) => (orbit.enabled = !(e as unknown as { value: boolean }).value),
  )
  log('controls', 'orbit + transform created')

  // (d) picking: raycast the instanced mesh, and rays against oriented boxes.
  const raycaster = new THREE.Raycaster()
  const box = model.boundingBox!.clone()
  function pickBoxes(ray: THREE.Ray): number | null {
    let best: number | null = null
    let bestDistance = Infinity
    const hit = new THREE.Vector3()
    for (let i = 0; i < spots.length; i++) {
      const local = new THREE.Box3(box.min.clone().add(spots[i]!), box.max.clone().add(spots[i]!))
      if (ray.intersectBox(local, hit)) {
        const d = hit.distanceTo(ray.origin)
        if (d < bestDistance) [best, bestDistance] = [i, d]
      }
    }
    return best
  }
  const target = spots[Math.min(37, spots.length - 1)]!.clone().add(new THREE.Vector3(0, 0.2, 0))
  camera.updateMatrixWorld()
  const ndc = target.clone().project(camera)
  raycaster.setFromCamera(new THREE.Vector2(ndc.x, ndc.y), camera)
  let t = performance.now()
  const hits = raycaster.intersectObject(agvs)
  const raycastMs = performance.now() - t
  t = performance.now()
  const boxHit = pickBoxes(raycaster.ray)
  const boxMs = performance.now() - t
  log('pick', {
    raycast: hits[0]?.instanceId ?? null,
    raycastMs: +raycastMs.toFixed(2),
    boxes: boxHit,
    boxesMs: +boxMs.toFixed(2),
  })

  // (a) labels: CSS2D, hidden when a static volume is between them and the camera.
  const tags: CSS2DObject[] = []
  for (let i = 0; i < count; i += Math.max(1, Math.floor(count / 60))) {
    const div = document.createElement('div')
    div.textContent = `agv-${i}`
    Object.assign(div.style, { font: '11px system-ui', background: '#fffc', padding: '0 3px' })
    const label = new CSS2DObject(div)
    label.position.copy(spots[i]!).add(new THREE.Vector3(0, 0.6, 0))
    scene.add(label)
    tags.push(label)
  }
  const occluder = new THREE.Raycaster()
  function occlude(): number {
    let hidden = 0
    const start = performance.now()
    for (const label of tags) {
      const direction = label.position.clone().sub(camera.position)
      const distance = direction.length()
      occluder.set(camera.position, direction.normalize())
      occluder.far = distance - 0.1
      const blocked = occluder.intersectObjects(statics, false).length > 0
      label.visible = !blocked
      if (blocked) hidden++
    }
    log('occlusion', { labels: tags.length, hidden, ms: +(performance.now() - start).toFixed(2) })
    return hidden
  }
  occlude()

  // frame times
  const times: number[] = []
  let last = performance.now()
  let frames = 0
  renderer.setAnimationLoop(() => {
    const now = performance.now()
    times.push(now - last)
    last = now
    frames++
    if (frames % 10 === 0) occlude()
    renderer.render(scene, camera)
    labels.render(scene, camera)
    if (frames === 120) {
      const sorted = times.slice(20).sort((a, b) => a - b)
      log('frames', {
        median: +sorted[Math.floor(sorted.length / 2)]!.toFixed(1),
        p95: +sorted[Math.floor(sorted.length * 0.95)]!.toFixed(1),
        calls: renderer.info.render.drawCalls,
        triangles: renderer.info.render.triangles,
      })
      log('done', true)
    }
  })
}

main().catch((error: unknown) => {
  log('error', error instanceof Error ? `${error.message}\n${error.stack}` : String(error))
})
