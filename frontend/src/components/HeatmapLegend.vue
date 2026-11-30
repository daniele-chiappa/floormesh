<script setup lang="ts">
/**
 * The legend of the heatmap on the floor (ADR-0023): what it shows, over which
 * stretch of the past, and what its colours mean.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Heatmap } from '@floormesh/contracts'
import { legendOf, rangeLabel } from '@/lib/heatmaps'
import { SPANS } from '@/lib/timeline'

const props = defineProps<{
  heatmap: Heatmap | null
  loading: boolean
  /** The stretch it covers, in ms (the timeline's, while replaying). */
  length: number
}>()
const emit = defineEmits<{ length: [ms: number]; close: [] }>()
const { t } = useI18n()

const legend = computed(() => (props.heatmap ? legendOf(props.heatmap) : null))
</script>

<template>
  <section
    class="heatmap-legend"
    :aria-label="t('heatmapLegend.label')"
    :data-metric="heatmap?.metric ?? ''"
    :data-loading="loading"
  >
    <header>
      <strong>{{ legend?.title ?? t('heatmapLegend.label') }}</strong>
      <!-- Its «?», where the page gives one. -->
      <slot />
      <select
        name="heatmap-span"
        :aria-label="t('heatmapLegend.span')"
        :value="length"
        @change="emit('length', Number(($event.target as HTMLSelectElement).value))"
      >
        <option v-for="s in SPANS" :key="s.ms" :value="s.ms">{{ s.label }}</option>
      </select>
      <button
        type="button"
        class="close"
        :aria-label="t('heatmapLegend.hide')"
        @click="emit('close')"
      >
        ×
      </button>
    </header>
    <template v-if="heatmap && legend">
      <div class="range">
        {{ rangeLabel(Date.parse(heatmap.since), Date.parse(heatmap.until)) }}
        <small v-if="loading">{{ t('heatmapLegend.loading') }}</small>
      </div>
      <div class="bar" :style="{ background: legend.gradient }" />
      <div class="ticks">
        <span v-for="(tick, i) in legend.ticks" :key="i">{{ tick }}</span>
      </div>
      <p v-if="legend.note" class="note">{{ legend.note }}</p>
    </template>
    <div v-else class="range">{{ t('heatmapLegend.waiting') }}</div>
  </section>
</template>

<style scoped>
.heatmap-legend {
  position: absolute;
  left: 10px;
  bottom: 52px;
  z-index: 10;
  width: 220px;
  padding: 6px 8px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 12px;
}

header {
  display: flex;
  gap: 6px;
  align-items: center;
}

header strong {
  flex: 1;
}

select {
  font-size: 11px;
}

.close {
  padding: 0 4px;
  border: 0;
  background: none;
  cursor: pointer;
}

.range {
  margin: 2px 0 4px;
  color: var(--fm-muted);
  font-variant-numeric: tabular-nums;
}

.bar {
  height: 10px;
  border-radius: 2px;
}

.ticks {
  display: flex;
  justify-content: space-between;
  font-variant-numeric: tabular-nums;
}

.note {
  margin: 4px 0 0;
  color: var(--fm-muted);
}
</style>
