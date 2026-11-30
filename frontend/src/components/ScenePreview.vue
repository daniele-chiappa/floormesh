<script setup lang="ts">
/**
 * A floor scene without live entities: to preview maps and drafts, and to pick a
 * view's camera, in 2D or in 3D.
 */
import { onBeforeUnmount, onMounted, shallowRef, watch } from 'vue'

import { DEFAULT_FOV, DEFAULT_WALLS, Engine, WidgetLibrary } from '@floormesh/engine'
import type { Camera, FloorScene, LayerSelection, ViewWalls } from '@floormesh/contracts'

const props = defineProps<{
  scene: FloorScene | null
  layers?: LayerSelection | null
  camera?: Camera | null
  mode?: '2d' | '3d'
  /** How walls are drawn in 3D (iteration 19); none: whole. */
  walls?: ViewWalls | null
}>()

function showWalls(): void {
  const { mode, plinth } = props.walls ?? { ...DEFAULT_WALLS, mode: 'high' as const }
  engine.value?.setWalls({ mode, plinth })
}

const stage = shallowRef<HTMLDivElement>()
const engine = shallowRef<Engine>()
let fitScale = 1

function show(): void {
  const current = engine.value
  if (!current || !props.scene) return
  current.loadScene(props.scene)
  current.setLayers(props.layers ?? null)
  current.fit()
  fitScale = current.view.scale
  if (props.camera) {
    current.view.center = { x: props.camera.center[0], y: props.camera.center[1] }
    current.view.scale = fitScale * props.camera.zoom
    const { position, target, fov } = props.camera
    if (current.renderMode === '3d' && position && target) {
      current.setCamera3D({ position, target, fov: fov ?? DEFAULT_FOV })
    }
  }
}

/** The current camera, as a view stores it (zoom relative to fitting the floor). */
function currentCamera(): Camera | null {
  const current = engine.value
  if (!current) return null
  const round = (n: number) => Math.round(n * 100) / 100
  const flat = {
    center: [round(current.view.center.x), round(current.view.center.y)] as [number, number],
    zoom: round(current.view.scale / fitScale),
  }
  if (current.renderMode !== '3d') return { ...flat, position: null, target: null, fov: null }
  const camera = current.camera3D()
  const vec = (v: number[]) => v.map(round) as [number, number, number]
  return {
    center: [round(camera.target[0]), round(camera.target[1])],
    zoom: flat.zoom,
    position: vec(camera.position),
    target: vec(camera.target),
    fov: round(camera.fov),
  }
}

onMounted(async () => {
  // The widget library draws fixtures with their icons; without it, they are footprints.
  const widgets = await WidgetLibrary.load().catch(() => WidgetLibrary.from([], {}))
  engine.value = await Engine.create(stage.value!, {
    widgets,
    labels: false,
    mode: props.mode ?? '2d',
  })
  show()
  showWalls()
})
watch(() => [props.scene, props.layers], show)
watch(() => props.walls, showWalls, { deep: true })
watch(
  () => props.mode,
  (mode) => engine.value?.setMode(mode ?? '2d'),
)
onBeforeUnmount(() => engine.value?.dispose())

defineExpose({ currentCamera })
</script>

<template>
  <div ref="stage" class="scene-preview" />
</template>

<style scoped>
.scene-preview {
  position: relative;
  height: 22rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  overflow: hidden;
  isolation: isolate;
}
</style>
