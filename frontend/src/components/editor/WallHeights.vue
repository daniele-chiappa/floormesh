<script setup lang="ts">
/**
 * A wall's segments of their own heights (iteration 19): a row a segment in the order drawn,
 * its length and its height; a blank one is the wall's (its placeholder). Edits go through
 * the editor's history.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  commands,
  heightsOf,
  keptHeights,
  wallDimensions,
  type EditorController,
  type EditorItem,
} from '@floormesh/engine/editor'

const { t } = useI18n()
const props = defineProps<{ editor: EditorController; item: EditorItem }>()

const lengths = computed(() => wallDimensions(props.item).map((label) => label.text))
const heights = computed(() => heightsOf(props.item) ?? lengths.value.map(() => null))
/** The wall's height, which a blank segment has. */
const own = computed(() => Math.round(props.editor.wallHeight(props.item) * 1000) / 1000)

function set(segment: number, raw: string): void {
  const value = Number(raw.trim().replace(',', '.'))
  const next = [...heights.value]
  next[segment] =
    raw.trim() !== '' && Number.isFinite(value) && value > 0
      ? Math.round(value * 1000) / 1000
      : null
  if (next[segment] === heights.value[segment]) return
  // A height typed and left: a step of its own to undo.
  props.editor.history.execute(
    commands.setProperties(props.editor.document, [props.item.id], { heights: keptHeights(next) }),
  )
}
</script>

<template>
  <fieldset class="field heights">
    <legend>{{ t('wallHeights.legend') }}</legend>
    <label v-for="(length, n) in lengths" :key="n">
      <span class="segment">{{ n + 1 }} · {{ length }}</span>
      <input
        :name="`prop-heights-${n}`"
        type="number"
        min="0.05"
        step="0.05"
        :value="heights[n] ?? ''"
        :placeholder="`${own}`"
        @change="set(n, ($event.target as HTMLInputElement).value)"
      />
      <span class="muted">{{ `m` }}</span>
    </label>
  </fieldset>
</template>

<style scoped>
.heights label {
  display: grid;
  grid-template-columns: 1fr 6em auto;
  align-items: center;
  gap: 6px;
}

.segment {
  font-variant-numeric: tabular-nums;
}
</style>
