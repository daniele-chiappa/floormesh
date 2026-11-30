<script setup lang="ts">
/**
 * The Places tool panel (ADR-0025): the tree of the places the view shows,
 * what it shows in each (summed up the tree) and their head counts, as the
 * server counts them through the view. It asks again every few seconds; a
 * click shows the place on the map.
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { LiveTarget } from '@/api/live'
import { fetchPlaces } from '@/api/replay'
import type { IndicatorValue, PlaceSummary } from '@floormesh/contracts'
import { formatNumber } from '@/lib/format'
import { describeContents, describeEnergy, describeIndicator, describeMetrics } from '@/lib/places'

const props = defineProps<{ target: LiveTarget; every?: number }>()
const emit = defineEmits<{ locate: [place: PlaceSummary] }>()
const { t } = useI18n()

const places = ref<PlaceSummary[] | null>(null)
const failure = ref<string | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

async function load(): Promise<void> {
  try {
    places.value = [...(await fetchPlaces(props.target)).places]
    failure.value = null
  } catch (error) {
    failure.value = error instanceof Error ? error.message : String(error)
  }
}

/** A number as the language writes it, ungrouped. */
const number = (value: number) => formatNumber(value, { useGrouping: false })

/** The terms of an indicator: "1250 over 2980". */
function indicatorTitle(indicator: IndicatorValue): string {
  if (indicator.energy === null || indicator.per === null) return t('livePlaces.notEnoughData')
  return t('livePlaces.indicator', { energy: number(indicator.energy), per: number(indicator.per) })
}

/** Its shift, and why it stops, if it does: "morning shift · changeover". */
function shiftOf(place: PlaceSummary): string {
  const shift = t('livePlaces.shift', { shift: (place.shift ?? '').replace(/_/g, ' ') })
  return place.stop ? `${shift} · ${place.stop.replace(/_/g, ' ')}` : shift
}

onMounted(() => {
  void load()
  timer = setInterval(() => void load(), props.every ?? 5000)
})
onBeforeUnmount(() => clearInterval(timer))
</script>

<template>
  <div class="places-panel">
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <p v-else-if="places === null" class="muted">{{ t('livePlaces.loading') }}</p>
    <p v-else-if="!places.length" class="muted">{{ t('livePlaces.none') }}</p>
    <ul v-else role="tree" :aria-label="t('livePlaces.label')">
      <li
        v-for="place in places"
        :key="place.id"
        role="treeitem"
        :data-place="place.id"
        :style="{ paddingLeft: `${place.depth * 14}px` }"
      >
        <button type="button" class="name" @click="emit('locate', place)">
          {{ place.name ?? place.id }}
        </button>
        <span v-if="place.level" class="level">{{ place.level.replace(/_/g, ' ') }}</span>
        <span v-if="place.shift" class="shift" :data-stop="place.stop ?? ''">{{
          shiftOf(place)
        }}</span>
        <span class="contents">
          {{ describeContents(place.entities) || t('livePlaces.empty') }}
          <template v-if="place.people !== null">
            ·
            <span class="people">{{
              t('livePlaces.people', { n: formatNumber(place.people) }, place.people)
            }}</span></template
          >
          <template v-if="place.present !== null">
            ·
            <span class="present">{{
              t('livePlaces.present', { n: formatNumber(place.present) }, place.present)
            }}</span></template
          >
        </span>
        <span v-if="describeMetrics(place.metrics)" class="metrics">{{
          describeMetrics(place.metrics)
        }}</span>
        <span v-if="describeEnergy(place.energy ?? [])" class="energy">{{
          describeEnergy(place.energy ?? [])
        }}</span>
        <span
          v-for="indicator in place.indicators ?? []"
          :key="indicator.id"
          class="indicator"
          :data-indicator="indicator.id"
          :title="indicatorTitle(indicator)"
          >{{ describeIndicator(indicator) }}</span
        >
        <span v-if="place.assigned?.length" class="assigned">{{
          t('livePlaces.assigned', { names: place.assigned.join(', ') })
        }}</span>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.places-panel {
  font-size: 12px;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  display: flex;
  flex-wrap: wrap;
  gap: 0 6px;
  align-items: baseline;
  padding-top: 3px;
  padding-bottom: 3px;
  border-bottom: 1px solid var(--fm-border);
}

.name {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-fg);
  font-weight: 600;
  font-size: 12px;
  cursor: pointer;
}

.name:hover {
  color: var(--fm-accent);
}

.level,
.assigned {
  flex-basis: 100%;
  color: var(--fm-muted);
}

.shift {
  color: var(--fm-muted);
  font-size: 11px;
}

.shift[data-stop]:not([data-stop='']) {
  color: var(--fm-accent);
}

.contents,
.metrics,
.energy,
.indicator {
  flex-basis: 100%;
  color: var(--fm-muted);
}

.metrics,
.energy,
.indicator {
  font-variant-numeric: tabular-nums;
}

.indicator {
  color: var(--fm-fg);
}

.muted {
  color: var(--fm-muted);
}

.error {
  color: var(--fm-error);
}
</style>
