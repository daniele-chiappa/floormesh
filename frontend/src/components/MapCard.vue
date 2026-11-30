<script setup lang="ts">
/**
 * A card anchored on the map (ADR-0038): its box stands over the card's place, on its
 * floor, following pan and zoom (and the camera in 3D) frame by frame, like an anchored
 * window. Its `size` gives its width and largest height. Folded, or with the map zoomed
 * out too far, it shows its title only; anyone may fold or unfold it for themselves,
 * its `collapsed` attribute says how it starts. Its icon stays on the map below it:
 * that is what is picked and dragged.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Engine, WidgetLibrary } from '@floormesh/engine'
import { CARD_MIN_SCALE, cardOf } from '@/lib/cards'
import CardBody from './CardBody.vue'

const props = defineProps<{
  engine: Engine
  entityId: string
  /** Bumped by the map whenever entities change. */
  version: number
  operateIn?: string | null
  widgets?: WidgetLibrary
}>()
const emit = defineEmits<{
  open: [id: string]
  done: [message: string]
  failed: [message: string]
}>()

const { t } = useI18n()

const element = ref<HTMLElement | null>(null)
const card = computed(() => {
  void props.version
  const entity = props.engine.entity(props.entityId)
  return entity ? cardOf(entity) : null
})
const folded = ref(card.value?.collapsed ?? false)
/** The map is zoomed out too far for its content. */
const far = ref(false)
watch(
  () => card.value?.collapsed,
  (collapsed) => (folded.value = collapsed ?? false),
)

let stop: (() => void) | undefined

function follow(): void {
  const el = element.value
  if (!el) return
  const point = props.engine.project(props.entityId)
  el.style.visibility = point ? '' : 'hidden'
  if (!point) return
  el.style.transform = `translate(${point.x}px, ${point.y}px) translate(-50%, calc(-100% - 14px))`
  far.value = props.engine.pixelScale() < CARD_MIN_SCALE
}

onMounted(() => {
  stop = props.engine.on('frame', follow)
  follow()
})
onBeforeUnmount(() => stop?.())
</script>

<template>
  <section
    v-if="card"
    ref="element"
    class="map-card"
    :class="{ folded, far }"
    :data-card="entityId"
    :style="{ width: `${card.size[0]}px`, maxHeight: `${card.size[1]}px` }"
  >
    <header>
      <strong :title="card.title || entityId">{{ card.title || entityId }}</strong>
      <button
        type="button"
        name="card-fold"
        :aria-pressed="folded"
        :title="folded ? t('mapCard.unfold') : t('mapCard.fold')"
        @click="folded = !folded"
      >
        {{ folded ? '▸' : '▾' }}
      </button>
      <button
        type="button"
        name="card-open"
        :title="t('mapCard.open')"
        @click="emit('open', entityId)"
      >
        ⧉
      </button>
    </header>
    <CardBody
      class="body"
      :engine="engine"
      :entity-id="entityId"
      :version="version"
      :operate-in="operateIn"
      :widgets="widgets"
      @done="(m) => emit('done', m)"
      @failed="(m) => emit('failed', m)"
    />
  </section>
</template>

<style scoped>
.map-card {
  position: absolute;
  left: 0;
  top: 0;
  z-index: 10;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--fm-surface);
  color: var(--fm-fg);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  box-shadow: 0 2px 10px rgba(0, 0, 0, 0.16);
  font-size: 12px;
  line-height: 1.4;
}

.map-card.folded,
.map-card.far {
  width: auto !important;
  max-width: 220px;
}

.folded .body,
.far .body,
.far button {
  display: none;
}

header {
  display: flex;
  flex: none;
  gap: 2px;
  align-items: center;
  padding: 2px 4px 2px 8px;
}

header strong {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

header button {
  /* A target of 24 × 24 px at least (WCAG 2.5.8). */
  flex: none;
  box-sizing: border-box;
  min-width: 24px;
  min-height: 24px;
  padding: 0 4px;
  border: 0;
  background: none;
  color: var(--fm-muted);
  font-size: 12px;
  line-height: 18px;
}

.body {
  overflow: auto;
  padding: 0 8px 6px;
}
</style>
