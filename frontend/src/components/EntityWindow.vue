<script setup lang="ts">
/**
 * A window of the map (ADR-0024): an entity's popup or a tool panel. Anchored
 * above its entity, it follows it on every frame (via `engine.project`,
 * without going through Vue's reactivity), within the map, under its toolbar and
 * over its alarm bar: below the entity when there is no room above (iteration 22),
 * beside it when there is none below, never over the windows kept on the map when it
 * can help it (`anchoredAt`); taller than the map leaves it, its body scrolls.
 * Otherwise it lies where the map places it: floating, or in a dock area.
 *
 * It tells the map where its header is dragged (`grab`, `drag`, `drop`, in the
 * map's pixels) and the map decides: detach an anchored popup, move a floating
 * window, dock it or take it out of its area. A floating window resizes from
 * its corner. Under the pointer, an anchored popup holds still, so that its
 * buttons can be pressed while its entity moves. The window says when its
 * entity is no longer in the view, and which elevator's car it is in (ADR-0068).
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Engine } from '@floormesh/engine'
import {
  anchoredAt,
  anchoredHeight,
  type Bounds,
  type MapWindow,
  type Point,
  type Rect,
  type WindowPlace,
} from '@/lib/windows'

const props = defineProps<{
  engine: Engine
  window: MapWindow
  place: WindowPlace
  /** Where the floor is drawn in the map (anchored popups point at their entity there). */
  offset: Point
  /** The map's size, which an anchored window stays within. */
  bounds: Bounds
  /** The bottom of the map's toolbar, which an anchored window stays under. */
  clear: number
  /** How far from the map's bottom an anchored window stays: the alarm bar's band. */
  bottom?: number
  /** The windows kept on the map, which an anchored window opens beside when it can. */
  avoid?: readonly Rect[]
  /** The popup a click opened (not kept): it can be detached. */
  current: boolean
  /** Its entity is no longer in the view. */
  gone: boolean
  /** Another window may be kept. */
  canDetach: boolean
  /** In a dock area's column at a side: it collapses to its header. */
  collapsible: boolean
  title: string
  zIndex: number
  /** The map keeps its entity in the middle, on its floor. */
  following?: boolean
  /** What its entity is in (`riding`): a car (`car`), shown by the view or not (`shown`),
   * or a shaft no car is reported for. */
  riding?: { id: string; car: boolean; shown: boolean } | null
}>()
const emit = defineEmits<{
  close: []
  detach: [rect: Rect]
  grab: [grab: { dx: number; dy: number; rect: Rect }]
  drag: [pointer: Point]
  drop: [pointer: Point]
  resize: [rect: Rect]
  raise: []
  locate: []
  follow: []
  /** Open the window of this entity (the car it is in). */
  open: [id: string]
  collapse: []
  hover: [on: boolean]
}>()

const { t } = useI18n()

const element = ref<HTMLDivElement>()
let stop: (() => void) | undefined
let drag: { pointer: number; x: number; y: number; moved: boolean } | null = null
let resizing: ResizeObserver | undefined
/** Its size, as last observed: an anchored window is placed by it on every frame. */
let size: Bounds = { width: 0, height: 0 }
/** The pointer is over it: an anchored popup holds still, for its buttons to be pressed. */
let hovering = false

function mapBox(): DOMRect {
  const el = element.value!
  return (el.offsetParent ?? el.parentElement)!.getBoundingClientRect()
}

/** Where the window is now, in the map's pixels. */
function rectNow(): Rect {
  const box = element.value!.getBoundingClientRect()
  const map = mapBox()
  return { x: box.left - map.left, y: box.top - map.top, width: box.width, height: box.height }
}

function pointerOf(event: PointerEvent): Point {
  const map = mapBox()
  return { x: event.clientX - map.left, y: event.clientY - map.top }
}

function follow(): void {
  const el = element.value
  if (!el || props.place.rect || hovering) return
  const point = props.engine.project(props.window.id)
  el.style.visibility = point ? '' : 'hidden'
  if (point) {
    const at = anchoredAt(
      { x: point.x + props.offset.x, y: point.y + props.offset.y },
      size,
      props.bounds,
      props.clear,
      props.bottom,
      props.avoid,
    )
    el.style.transform = `translate(${at.x}px, ${at.y}px)`
    el.dataset.side = at.side
  }
}

/** Anchored, it is never taller than the map leaves it: its body scrolls instead. */
const maxHeight = computed(() => `${anchoredHeight(props.bounds, props.clear, props.bottom)}px`)

function anchor(): void {
  stop?.()
  stop = undefined
  const el = element.value
  if (!el) return
  if (props.place.rect) {
    el.style.transform = ''
    el.style.visibility = ''
  } else {
    size = { width: el.offsetWidth, height: el.offsetHeight }
    stop = props.engine.on('frame', follow)
    follow()
  }
}

function grab(event: PointerEvent): void {
  if (event.button !== 0 || (event.target as HTMLElement).closest('button, a')) return
  const rect = rectNow()
  const at = pointerOf(event)
  drag = { pointer: event.pointerId, x: event.clientX, y: event.clientY, moved: false }
  emit('grab', { dx: at.x - rect.x, dy: at.y - rect.y, rect })
  window.addEventListener('pointermove', move)
  window.addEventListener('pointerup', release)
  window.addEventListener('pointercancel', release)
  event.preventDefault() // no text selection while dragging
}

function move(event: PointerEvent): void {
  if (!drag || event.pointerId !== drag.pointer) return
  if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 4) return
  drag.moved = true
  emit('drag', pointerOf(event))
}

function release(event: PointerEvent): void {
  if (!drag || event.pointerId !== drag.pointer) return
  const moved = drag.moved
  drag = null
  unlisten()
  if (moved) emit('drop', pointerOf(event))
}

function unlisten(): void {
  window.removeEventListener('pointermove', move)
  window.removeEventListener('pointerup', release)
  window.removeEventListener('pointercancel', release)
}

/** Resized from its corner (CSS `resize`): tell the map, which keeps it within bounds. */
function watchSize(): void {
  resizing = new ResizeObserver(() => {
    const rect = props.place.rect
    const el = element.value
    if (el) size = { width: el.offsetWidth, height: el.offsetHeight }
    if (!rect || !el || drag || props.place.area) return
    const width = el.offsetWidth
    const height = el.offsetHeight
    if (Math.abs(width - rect.width) > 1 || Math.abs(height - rect.height) > 1) {
      emit('resize', { ...rect, width, height })
    }
  })
  resizing.observe(element.value!)
}

function onHover(on: boolean): void {
  hovering = on
  emit('hover', on)
}

watch(() => props.place.rect === null, anchor)

onMounted(() => {
  anchor()
  watchSize()
})
onBeforeUnmount(() => {
  stop?.()
  resizing?.disconnect()
  unlisten()
})
</script>

<template>
  <div
    v-show="!place.hidden"
    ref="element"
    class="entity-window"
    :class="{
      'entity-popup': current,
      popup: current,
      floating: place.rect !== null && !place.area,
      docked: place.area !== null,
      collapsed: collapsible && window.collapsed,
      kept: !current,
      'by-itself': window.occurrence !== undefined,
      gone,
    }"
    role="dialog"
    :aria-label="title"
    :data-entity="window.kind === 'entity' ? window.id : null"
    :data-tool="window.kind === 'tool' ? window.id : null"
    :data-window="window.key"
    :data-area="place.area"
    :style="
      place.rect
        ? {
            left: `${place.rect.x}px`,
            top: `${place.rect.y}px`,
            width: `${place.rect.width}px`,
            height: `${place.rect.height}px`,
            zIndex,
          }
        : { zIndex, maxHeight }
    "
    @pointerdown="emit('raise')"
    @mouseenter="onHover(true)"
    @mouseleave="onHover(false)"
  >
    <div class="bar" @pointerdown="grab">
      <button
        v-if="collapsible"
        type="button"
        name="collapse"
        :aria-expanded="!window.collapsed"
        :aria-label="window.collapsed ? t('entityWindow.expand') : t('entityWindow.collapse')"
        :title="window.collapsed ? t('entityWindow.expand') : t('entityWindow.collapse')"
        @click="emit('collapse')"
      >
        {{ window.collapsed ? '▸' : '▾' }}
      </button>
      <span class="title" :title="title">{{ title }}</span>
      <!-- A tool's or a link's «?», beside its title. -->
      <slot name="help" />
      <button
        v-if="window.kind === 'entity'"
        type="button"
        name="locate"
        :aria-label="t('entityWindow.locate')"
        :title="t('entityWindow.locate')"
        @click="emit('locate')"
      >
        ⌖
      </button>
      <button
        v-if="window.kind === 'entity'"
        type="button"
        name="follow"
        :aria-pressed="!!following"
        :aria-label="t('entityWindow.follow')"
        :title="following ? t('entityWindow.unfollow') : t('entityWindow.follow')"
        @click="emit('follow')"
      >
        ⇢
      </button>
      <button
        v-if="current"
        type="button"
        name="detach"
        :disabled="!canDetach"
        :aria-label="t('entityWindow.detach')"
        :title="canDetach ? t('entityWindow.detach') : t('entityWindow.tooMany')"
        @click="emit('detach', rectNow())"
      >
        ⧉
      </button>
      <button
        type="button"
        class="close"
        :aria-label="t('entityWindow.close')"
        @click="emit('close')"
      >
        ×
      </button>
    </div>
    <p v-if="gone" class="gone-note">{{ t('entityWindow.gone') }}</p>
    <p v-if="riding" class="riding-note">
      <i18n-t v-if="riding.car" keypath="entityWindow.inCar" tag="span" scope="global">
        <template #car>
          <button
            v-if="riding.shown"
            type="button"
            name="riding"
            :title="t('entityWindow.itsWindow')"
            @click="emit('open', riding.id)"
          >
            {{ riding.id }}</button
          ><template v-else>{{ riding.id }}</template>
        </template>
      </i18n-t>
      <i18n-t v-else keypath="entityWindow.inShaft" tag="span" scope="global">
        <template #shaft>{{ riding.id }}</template>
      </i18n-t>
    </p>
    <div class="body">
      <slot />
    </div>
  </div>
</template>

<style scoped>
.entity-window {
  position: absolute;
  left: 0;
  top: 0;
  box-sizing: border-box; /* its rect is its border box: resizing does not make it grow */
  display: flex;
  flex-direction: column;
  max-width: 280px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.18);
  font-size: 13px;
  line-height: 1.4;
}

.floating {
  max-width: none;
  min-width: 200px;
  min-height: 80px;
  resize: both;
  overflow: hidden;
}

.docked {
  max-width: none;
  overflow: hidden;
  border-radius: 0;
  box-shadow: none;
}

.collapsed .body,
.collapsed .gone-note,
.collapsed .riding-note {
  display: none;
}

.bar {
  display: flex;
  flex: none;
  gap: 2px;
  align-items: center;
  height: 24px;
  padding: 0 4px 0 10px;
  cursor: grab;
  user-select: none;
  touch-action: none;
}

.docked .bar {
  background: var(--fm-bg);
  border-bottom: 1px solid var(--fm-border);
}

.collapsed .bar {
  border-bottom: 0;
}

.bar:active {
  cursor: grabbing;
}

.title {
  flex: 1;
  overflow: hidden;
  color: var(--fm-muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bar button {
  /* A target of 24 × 24 px at least (WCAG 2.5.8): the bar is as tall. */
  box-sizing: border-box;
  min-width: 24px;
  min-height: 24px;
  padding: 0 4px;
  border: 0;
  background: none;
  color: var(--fm-muted);
  font-size: 15px;
  line-height: 1.2;
  cursor: pointer;
}

.bar button:hover:not(:disabled) {
  color: var(--fm-fg);
}

.bar button:disabled {
  opacity: 0.4;
  cursor: default;
}

.bar button[aria-pressed='true'] {
  color: var(--fm-accent);
}

.bar .close {
  font-size: 18px;
  line-height: 1;
}

.bar [name='collapse'] {
  margin-left: -6px;
  font-size: 11px;
}

.body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 2px 12px 10px;
}

.gone {
  border-style: dashed;
}

.gone .body {
  opacity: 0.55;
  filter: grayscale(1);
}

.gone-note {
  margin: 0;
  padding: 0 12px;
  color: var(--fm-muted);
  font-size: 11px;
  font-style: italic;
}

.riding-note {
  margin: 0;
  padding: 0 12px;
  font-size: 12px;
}

.riding-note button {
  padding: 0;
  border: none;
  background: none;
  color: var(--fm-accent);
  font: inherit;
  text-decoration: underline;
  cursor: pointer;
}
</style>
