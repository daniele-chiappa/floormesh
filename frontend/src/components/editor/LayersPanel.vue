<script setup lang="ts">
/**
 * Layers of the floor: the drawings (read only: show or hide each file and each layer,
 * fade them, snap to them) and the sketch (show, lock). What new shapes are drawn as is
 * chosen next to the tools.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import HelpLink from '@/components/HelpLink.vue'
import { layerName } from '@/lib/sketch-layers'

const props = defineProps<{
  drawingLayers: { name: string; count: number }[]
  /** The floor's drawings, by file, with the primitives each made. */
  drawingSources: { name: string; count: number }[]
  hiddenSources: ReadonlySet<string>
  /** 0.1 to 1. */
  drawingsOpacity: number
  sketchLayers: { name: string; count: number }[]
  hiddenDrawings: ReadonlySet<string>
  hiddenSketch: ReadonlySet<string>
  lockedSketch: ReadonlySet<string>
  snapToDrawings: boolean
  /** Ids of drawing elements the floor hides. */
  hidden: string[]
  busy: boolean
}>()
const { t } = useI18n()
/** The sketch's layers, a preset's by its name in the interface's language (`label`). */
const sketch = computed(() =>
  props.sketchLayers.map((layer) => ({ ...layer, label: layerName(layer.name) ?? layer.name })),
)
const emit = defineEmits<{
  toggleDrawing: [name: string]
  toggleSource: [file: string]
  drawingsOpacity: [opacity: number]
  toggleSketch: [name: string]
  toggleLock: [name: string]
  snapToDrawings: [on: boolean]
  restore: [id: string]
}>()
</script>

<template>
  <aside class="panel layers" :aria-label="t('layersPanel.label')">
    <div class="section-head">
      <h2>{{ t('layersPanel.sketch') }}</h2>
      <HelpLink guide="editor" section="the-screen" :topic="t('layersPanel.label')" />
    </div>
    <p v-if="!sketchLayers.length" class="muted">{{ t('layersPanel.nothing') }}</p>
    <ul>
      <li v-for="layer in sketch" :key="layer.name" :data-layer="layer.name">
        <label
          ><input
            type="checkbox"
            :checked="!hiddenSketch.has(layer.name)"
            :aria-label="t('layersPanel.show', { name: layer.label })"
            @change="emit('toggleSketch', layer.name)"
          />
          {{ layer.label }}
          <code v-if="layer.label !== layer.name" class="id">{{ layer.name }}</code>
          <span class="muted">{{ layer.count }}</span></label
        >
        <button
          type="button"
          class="lock"
          :aria-pressed="lockedSketch.has(layer.name)"
          :title="
            lockedSketch.has(layer.name)
              ? t('layersPanel.unlock', { name: layer.label })
              : t('layersPanel.lock', { name: layer.label })
          "
          @click="emit('toggleLock', layer.name)"
        >
          {{ t('layersPanel.lockShort')
          }}<span class="visually-hidden">{{ ` ${layer.label}` }}</span>
        </button>
      </li>
    </ul>

    <h2>{{ t('layersPanel.drawings') }}</h2>
    <p class="muted">{{ t('layersPanel.drawingsAbout') }}</p>
    <label class="snap"
      ><input
        type="checkbox"
        name="snap-drawings"
        :checked="snapToDrawings"
        @change="emit('snapToDrawings', ($event.target as HTMLInputElement).checked)"
      />
      {{ t('layersPanel.snap') }}</label
    >
    <label class="field opacity">
      {{ t('layersPanel.opacity', { percent: Math.round(drawingsOpacity * 100) }) }}
      <input
        type="range"
        name="drawings-opacity"
        min="0.1"
        max="1"
        step="0.05"
        :value="drawingsOpacity"
        @input="emit('drawingsOpacity', Number(($event.target as HTMLInputElement).value))"
      />
    </label>
    <ul v-if="drawingSources.length" class="sources" :aria-label="t('layersPanel.files')">
      <li v-for="source in drawingSources" :key="source.name">
        <label
          ><input
            type="checkbox"
            :checked="!hiddenSources.has(source.name)"
            :aria-label="t('layersPanel.show', { name: source.name })"
            @change="emit('toggleSource', source.name)"
          />
          <code>{{ source.name }}</code> <span class="muted">{{ source.count }}</span></label
        >
      </li>
    </ul>
    <ul>
      <li v-for="layer in drawingLayers" :key="layer.name">
        <label
          ><input
            type="checkbox"
            :checked="!hiddenDrawings.has(layer.name)"
            :aria-label="t('layersPanel.show', { name: layer.name })"
            @change="emit('toggleDrawing', layer.name)"
          />
          {{ layer.name }} <span class="muted">{{ layer.count }}</span></label
        >
      </li>
    </ul>

    <template v-if="hidden.length">
      <div class="section-head">
        <h2>{{ t('layersPanel.hidden') }}</h2>
        <HelpLink
          guide="editor"
          section="correcting-the-drawings"
          :topic="t('layersPanel.hidden')"
        />
      </div>
      <!-- Many, once a box of racks was converted: listed on demand. -->
      <details class="hidden-list" :open="hidden.length <= 12">
        <summary>{{ t('layersPanel.elements', { n: hidden.length }, hidden.length) }}</summary>
        <ul>
          <li v-for="id in hidden" :key="id">
            <code>{{ id }}</code>
            <button
              type="button"
              class="lock"
              :disabled="busy"
              :aria-label="t('layersPanel.restoreLabel', { id })"
              @click="emit('restore', id)"
            >
              {{ t('layersPanel.restore') }}
            </button>
          </li>
        </ul>
      </details>
    </template>
  </aside>
</template>

<style scoped>
.hidden-list summary {
  cursor: pointer;
  color: var(--fm-muted);
}

.panel {
  padding: 10px 12px;
  overflow-y: auto;
  font-size: 13px;
}

h2 {
  margin: 12px 0 6px;
  font-size: 14px;
}

.section-head:first-child > h2 {
  margin-top: 0;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 2px 0;
}

/* A box beside its words, a target of 24 px at least (WCAG 2.5.8). */
li > label {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0 4px;
  min-height: 24px;
}

/* A layer's id, by its name: what views and layer rules call it. */
.id {
  color: var(--fm-muted);
  font-size: 11px;
}

.lock {
  min-width: 24px;
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  padding: 0 6px;
  font-size: 11px;
}

.lock[aria-pressed='true'] {
  color: var(--fm-accent);
}

.field,
.snap {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 6px 0;
}

.snap {
  flex-direction: row;
  align-items: center;
}

select {
  width: 100%;
}

.muted {
  color: var(--fm-muted);
}

.sources {
  margin-bottom: 6px;
  padding-bottom: 6px;
  border-bottom: 1px solid var(--fm-border);
}

.sources code {
  font-size: 12px;
  word-break: break-all;
}
</style>
