<script setup lang="ts">
/**
 * The Opening tool's bar (ADR-0062): what the next opening is and how wide, a click on a
 * wall then places it.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  OPENING_GENERATORS,
  standardWidth,
  STANDARD_WIDTHS,
  type OpeningGenerator,
  type OpeningSettings,
} from '@floormesh/engine/editor'

import HelpLink from '@/components/HelpLink.vue'
import { formatNumber } from '@/lib/format'

const { t } = useI18n()
const settings = defineModel<OpeningSettings>({ required: true })

const widths = computed(() => STANDARD_WIDTHS[settings.value.generator])

/** Another kind: its standard width nearest the one there was. */
function kind(generator: OpeningGenerator): void {
  settings.value = { generator, width: standardWidth(generator, settings.value.width) }
}

function width(raw: string): void {
  const value = Number(raw.replace(',', '.'))
  if (Number.isFinite(value) && value >= 0.3 && value <= 20)
    settings.value = { ...settings.value, width: value }
}
</script>

<template>
  <section class="opening" :aria-label="t('openingPanel.label')">
    <div class="section-head">
      <h2>{{ t('openingPanel.label') }}</h2>
      <HelpLink guide="editor" section="doors-gates-and-windows" :topic="t('openingPanel.label')" />
    </div>
    <label
      >{{ t('openingPanel.what') }}
      <select
        name="opening-kind"
        :value="settings.generator"
        @change="kind(($event.target as HTMLSelectElement).value as OpeningGenerator)"
      >
        <option v-for="g in OPENING_GENERATORS" :key="g" :value="g">
          {{ t(`openingPanel.kinds.${g}`) }}
        </option>
      </select>
    </label>
    <div class="widths" role="group" :aria-label="t('openingPanel.widths')">
      <button
        v-for="w in widths"
        :key="w"
        type="button"
        :name="`opening-width-${w}`"
        :class="{ chosen: Math.abs(settings.width - w) < 1e-9 }"
        @click="settings = { ...settings, width: w }"
      >
        {{ formatNumber(w, { minimumFractionDigits: 1, maximumFractionDigits: 2 }) }}
      </button>
    </div>
    <label
      >{{ t('openingPanel.width') }} <span class="muted">{{ `(m)` }}</span>
      <input
        name="opening-width"
        inputmode="decimal"
        :value="settings.width"
        @change="width(($event.target as HTMLInputElement).value)"
      />
    </label>
    <i18n-t keypath="openingPanel.about" tag="p" class="muted" scope="global">
      <template #tab
        ><kbd>{{ `Tab` }}</kbd></template
      >
      <template #h
        ><kbd>{{ `H` }}</kbd></template
      >
      <template #enter
        ><kbd>{{ t('keys.enter') }}</kbd></template
      >
    </i18n-t>
  </section>
</template>

<style scoped>
.opening {
  display: grid;
  gap: 0.5rem;
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.opening h2 {
  margin: 0;
  font-size: 14px;
}

.opening p {
  margin: 0;
}

.opening label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}

.widths {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
}

.widths .chosen {
  font-weight: 600;
  outline: 2px solid var(--fm-accent, #3b7dd8);
}

.muted {
  color: var(--fm-muted);
}
</style>
