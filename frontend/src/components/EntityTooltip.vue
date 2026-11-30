<script setup lang="ts">
/**
 * The tooltip of the entity under the pointer, pinned above it: it follows the
 * entity on every frame (via `engine.project`), without going through Vue's
 * reactivity.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

import type { Engine } from '@floormesh/engine'

const props = defineProps<{
  engine: Engine
  entityId: string
  /** Sanitized HTML (see `renderTemplate`). */
  html: string
}>()

const element = ref<HTMLDivElement>()
let stop: (() => void) | undefined

function place(): void {
  const el = element.value
  if (!el) return
  const point = props.engine.project(props.entityId)
  el.style.visibility = point ? '' : 'hidden'
  if (point)
    el.style.transform = `translate(${point.x}px, ${point.y}px) translate(-50%, calc(-100% - 16px))`
}

onMounted(() => {
  stop = props.engine.on('frame', place)
  place()
})
onBeforeUnmount(() => stop?.())
</script>

<template>
  <div ref="element" class="entity-popup tooltip" role="tooltip" :data-entity="entityId">
    <!-- The HTML comes from renderTemplate: Mustache-escaped, then sanitized by DOMPurify. -->
    <div class="content" v-html="html" />
  </div>
</template>

<style scoped>
.entity-popup {
  position: absolute;
  left: 0;
  top: 0;
  z-index: 35;
  max-width: 280px;
  padding: 4px 8px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.18);
  font-size: 13px;
  line-height: 1.4;
  pointer-events: none;
  white-space: nowrap;
}

.content :deep(h3) {
  margin: 0 0 6px;
  font-size: 14px;
}

.content :deep(.alert) {
  color: var(--fm-error);
}

.content :deep(dl) {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 10px;
  margin: 0;
}

.content :deep(dt) {
  color: var(--fm-muted);
}

.content :deep(dd) {
  margin: 0;
}

.content :deep(p) {
  margin: 0 0 6px;
}
</style>
