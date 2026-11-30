<script setup lang="ts">
/**
 * Copies of the selected shapes (iteration 15): duplicated, repeated in a series along a
 * direction or on a grid, and a rectangle split into a row of racks with aisles. Each is
 * one step to undo; copies get ids of their own.
 */
import { computed, reactive, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { arrange, formatLength, type EditorController } from '@floormesh/engine/editor'
import type { EditorItem } from '@floormesh/engine/editor'
import HelpLink from '@/components/HelpLink.vue'

const { t } = useI18n()
const props = defineProps<{
  editor: EditorController
  items: EditorItem[]
}>()

const series = reactive({ columns: 2, rows: 1, columnStep: 1, rowStep: 1, angle: 0 })
const row = reactive({ count: 2, aisle: 3, along: 'long' as 'long' | 'short' })

// A new selection: copies touching it, along the direction it is drawn in.
watch(
  () => props.items.map((item) => item.id).join(),
  () => {
    const angle = arrange.axisOf(props.items)
    const [along, across] = arrange.extentAlong(props.items, angle)
    series.angle = Math.round(angle * 100) / 100
    series.columnStep = along > 0 ? Math.round(along * 1000) / 1000 : 1
    series.rowStep = across > 0 ? Math.round(across * 1000) / 1000 : 1
  },
  { immediate: true },
)

const whole = (n: number) => Math.max(1, Math.floor(n || 1))
const total = computed(() => whole(series.columns) * whole(series.rows))
/** The single selected shape, when it is a rectangle: a row of racks can be made of it. */
const rectangle = computed(() => {
  const [only, ...more] = props.items
  return only && !more.length && arrange.rectangleOf(only.geometry) ? only : null
})
const layout = computed(() =>
  rectangle.value ? arrange.rackLayout(rectangle.value.geometry, { ...row }) : null,
)

function makeSeries(): void {
  const made = props.editor.series({
    columns: whole(series.columns),
    rows: whole(series.rows),
    columnStep: series.columnStep,
    rowStep: series.rowStep,
    angle: series.angle,
  })
  // The whole series is selected now: another click would repeat all of it.
  if (made.length) Object.assign(series, { columns: 2, rows: 1 })
}
</script>

<template>
  <section class="panel arrange" :aria-label="t('arrangePanel.label')">
    <div class="section-head">
      <h2>{{ t('arrangePanel.label') }}</h2>
      <HelpLink guide="editor" section="copies-and-series" :topic="t('arrangePanel.label')" />
    </div>
    <p class="row">
      <button type="button" name="duplicate" @click="editor.duplicate()">
        {{ t('arrangePanel.duplicate') }}
      </button>
      <span class="muted">{{ t('arrangePanel.duplicateAbout') }}</span>
    </p>
    <fieldset>
      <legend>{{ t('arrangePanel.series') }}</legend>
      <div class="grid">
        <label>
          {{ t('arrangePanel.columns') }}
          <input v-model.number="series.columns" name="series-columns" type="number" min="1" />
        </label>
        <label>
          {{ t('arrangePanel.rows') }}
          <input v-model.number="series.rows" name="series-rows" type="number" min="1" />
        </label>
        <label>
          {{ t('arrangePanel.columnStep') }}
          <input
            v-model.number="series.columnStep"
            name="series-column-step"
            type="number"
            step="0.01"
          />
        </label>
        <label>
          {{ t('arrangePanel.rowStep') }}
          <input v-model.number="series.rowStep" name="series-row-step" type="number" step="0.01" />
        </label>
        <label>
          {{ t('arrangePanel.direction') }}
          <input v-model.number="series.angle" name="series-angle" type="number" step="1" />
        </label>
      </div>
      <button type="button" name="make-series" :disabled="total < 2" @click="makeSeries">
        {{
          items.length > 1
            ? t('arrangePanel.makeTimes', { n: total, items: items.length })
            : t('arrangePanel.make', { n: total })
        }}
      </button>
      <p class="muted">{{ t('arrangePanel.seriesAbout') }}</p>
    </fieldset>
    <fieldset v-if="rectangle">
      <legend>{{ t('arrangePanel.rackRow') }}</legend>
      <div class="grid">
        <label>
          {{ t('arrangePanel.racks') }}
          <input v-model.number="row.count" name="rack-row-count" type="number" min="2" />
        </label>
        <label>
          {{ t('arrangePanel.aisle') }}
          <input v-model.number="row.aisle" name="rack-row-aisle" type="number" step="0.1" />
        </label>
        <label>
          {{ t('arrangePanel.along') }}
          <select v-model="row.along" name="rack-row-along">
            <option value="long">{{ t('arrangePanel.long') }}</option>
            <option value="short">{{ t('arrangePanel.short') }}</option>
          </select>
        </label>
      </div>
      <p v-if="layout" class="muted">
        {{ t('arrangePanel.depth', { depth: formatLength(layout.depth) }) }}
      </p>
      <p v-else class="error">{{ t('arrangePanel.tooNarrow', { n: row.count }) }}</p>
      <button type="button" name="rack-row" :disabled="!layout" @click="editor.rackRow({ ...row })">
        {{ t('arrangePanel.split', { n: row.count }) }}
      </button>
    </fieldset>
  </section>
</template>

<style scoped>
.panel {
  padding: 10px 12px;
  border-top: 1px solid var(--fm-border);
  font-size: 13px;
}

h2 {
  margin: 0 0 6px;
  font-size: 14px;
}

fieldset {
  margin: 8px 0 0;
  padding: 6px 8px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
}

.grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
  margin-bottom: 6px;
}

label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  font-size: 12px;
}

input,
select {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}

p {
  margin: 4px 0 0;
}

.muted {
  color: var(--fm-muted);
}

.error {
  color: var(--fm-error);
}
</style>
