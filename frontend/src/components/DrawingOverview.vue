<script setup lang="ts">
/**
 * A drawing at a glance, from its analysis (ADR-0057): each layer's extents in its CAD
 * colour, those left out dashed, and the crop, drawn by dragging across it. With a crop,
 * the view closes in on it, to drag a finer one: strays far away make a plant a dot in its
 * whole drawing. Coordinates are the drawing's own; nothing is built.
 */
import { computed, ref, shallowRef } from 'vue'
import { useI18n } from 'vue-i18n'

import type { DrawingBox } from '@floormesh/contracts'
import { aciColor } from '@/lib/drawing-import'

export interface OverviewLayer {
  name: string
  color: number
  extents: DrawingBox | null
  kept: boolean
}

const { t } = useI18n()
const props = defineProps<{
  extents: DrawingBox | null
  layers: OverviewLayer[]
  crop: DrawingBox | null
}>()
const emit = defineEmits<{ 'update:crop': [crop: DrawingBox | null] }>()

const svg = shallowRef<SVGSVGElement>()
const dragging = ref<{ from: [number, number]; to: [number, number] } | null>(null)
const whole = ref(false)

/** What is in view, with a margin: the crop, or the whole drawing. SVG's y points down, a
 * drawing's up. */
const frame = computed(() => {
  const e = props.crop && !whole.value ? props.crop : props.extents
  if (!e) return null
  const margin =
    Math.max(e.max[0] - e.min[0], e.max[1] - e.min[1], 1) * (e === props.crop ? 0.25 : 0.03)
  return {
    x: e.min[0] - margin,
    y: -e.max[1] - margin,
    width: e.max[0] - e.min[0] + 2 * margin,
    height: e.max[1] - e.min[1] + 2 * margin,
  }
})

const rect = (b: DrawingBox) => ({
  x: b.min[0],
  y: -b.max[1],
  width: Math.max(b.max[0] - b.min[0], 0),
  height: Math.max(b.max[1] - b.min[1], 0),
})

const shown = computed(() => props.layers.filter((l) => l.extents))
const drawn = computed<DrawingBox | null>(() => {
  const d = dragging.value
  if (!d) return props.crop
  return {
    min: [Math.min(d.from[0], d.to[0]), Math.min(d.from[1], d.to[1])],
    max: [Math.max(d.from[0], d.to[0]), Math.max(d.from[1], d.to[1])],
  }
})

function at(event: PointerEvent): [number, number] | null {
  const matrix = svg.value?.getScreenCTM()?.inverse()
  if (!matrix) return null
  const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix)
  return [p.x, -p.y]
}

function start(event: PointerEvent): void {
  const point = at(event)
  if (!point) return
  svg.value?.setPointerCapture?.(event.pointerId)
  dragging.value = { from: point, to: point }
}

function move(event: PointerEvent): void {
  const point = dragging.value && at(event)
  if (point && dragging.value) dragging.value = { ...dragging.value, to: point }
}

function end(): void {
  const box = drawn.value
  const size = frame.value ? Math.max(frame.value.width, frame.value.height) : 0
  dragging.value = null
  // A click, or a drag too small to mean a crop, changes nothing.
  if (box && box.max[0] - box.min[0] > size * 0.005 && box.max[1] - box.min[1] > size * 0.005) {
    whole.value = false
    emit('update:crop', rounded(box, size))
  }
}

/** A dragged crop to about a ten-thousandth of what is in view: whole millimetres on a
 * plant drawn in millimetres, not a pointer's sixteen digits. */
function rounded(box: DrawingBox, size: number): DrawingBox {
  const step = 10 ** Math.floor(Math.log10(size / 10_000))
  const round = (n: number) =>
    Number((Math.round(n / step) * step).toFixed(Math.max(0, -Math.log10(step))))
  return {
    min: [round(box.min[0]), round(box.min[1])],
    max: [round(box.max[0]), round(box.max[1])],
  }
}
</script>

<template>
  <svg
    v-if="frame"
    ref="svg"
    class="drawing-overview"
    :viewBox="`${frame.x} ${frame.y} ${frame.width} ${frame.height}`"
    preserveAspectRatio="xMidYMid meet"
    role="img"
    :aria-label="t('drawingOverview.label')"
    @pointerdown="start"
    @pointermove="move"
    @pointerup="end"
    @pointercancel="dragging = null"
  >
    <rect
      v-for="layer in shown"
      :key="layer.name"
      v-bind="rect(layer.extents!)"
      :class="['layer', { out: !layer.kept }]"
      :style="{ stroke: aciColor(layer.color) }"
      :data-layer="layer.name"
    >
      <title>{{ layer.name }}</title>
    </rect>
    <rect v-if="drawn" v-bind="rect(drawn)" class="crop" />
  </svg>
  <p v-else class="muted">{{ t('drawingOverview.empty') }}</p>
  <div v-if="frame && crop" class="actions">
    <button type="button" name="overview-zoom" @click="whole = !whole">
      {{ whole ? t('drawingOverview.crop') : t('drawingOverview.whole') }}
    </button>
  </div>
</template>

<style scoped>
.drawing-overview {
  display: block;
  width: 100%;
  height: 20rem;
  background: var(--fm-bg);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  cursor: crosshair;
  touch-action: none;
  color: var(--fm-fg);
}

.layer {
  fill: none;
  stroke-width: 1.5;
  vector-effect: non-scaling-stroke;
  opacity: 0.8;
}

.layer.out {
  stroke-dasharray: 4 3;
  opacity: 0.3;
}

.crop {
  fill: var(--fm-accent);
  fill-opacity: 0.12;
  stroke: var(--fm-accent);
  stroke-width: 2;
  stroke-dasharray: 6 4;
  vector-effect: non-scaling-stroke;
}
</style>
