<script setup lang="ts">
/**
 * A storage location's window (ADR-0040): its code (or a column's codes, from the top, in
 * 2D), where it is, and what the warehouse system says of it: its occupancy, the items it
 * holds, its other attributes, when and from where.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import { OCCUPANCY_COLORS, type LocationCell } from '@floormesh/engine'
import type { LiveLocationState } from '@floormesh/contracts'
import { formatDateTime, formatNumber } from '@/lib/format'

const props = defineProps<{
  cell: LocationCell
  /** The states the view knows, by code (of the cell's map). */
  stateOf: (code: string) => LiveLocationState | undefined
  /** Bumped when states change: read them again. */
  version: number
}>()
const emit = defineEmits<{ close: [] }>()
const { t, te } = useI18n()

const where = computed(() => {
  const c = props.cell
  if (c.bay === undefined) return t('locationPanel.byHand', { source: c.source })
  const named = { rack: c.source, bay: c.bay, slot: c.slot }
  return t(c.side === 2 ? 'locationPanel.whereOnSideB' : 'locationPanel.where', named)
})

/** What an occupancy is called; one newer than this client, as it is. */
function occupancyName(occupancy: string): string {
  if (occupancy === 'unknown') return t('locationPanel.noState')
  const key = `locationPanel.occupancy.${occupancy}`
  return te(key) ? t(key) : occupancy
}

/** Its codes from the top level down, with their states. */
const rows = computed(() => {
  void props.version
  return props.cell.codes
    .map((code, i) => ({ code, level: props.cell.levels[i] ?? null, state: props.stateOf(code) }))
    .reverse()
})

function colour(state: LiveLocationState | undefined): string {
  return OCCUPANCY_COLORS[state?.occupancy ?? 'unknown']
}

function when(at: string): string {
  return formatDateTime(at)
}

function quantity(qty: number | null, unit: string | null): string {
  if (qty === null) return ''
  const n = formatNumber(qty, { useGrouping: false })
  return unit ? `${n} ${unit}` : n
}
</script>

<template>
  <section
    class="location-panel"
    :aria-label="t('locationPanel.label')"
    :data-codes="cell.codes.join(' ')"
  >
    <header>
      <div>
        <strong>{{
          cell.codes.length === 1
            ? cell.codes[0]
            : t('locationPanel.slots', { n: formatNumber(cell.codes.length) }, cell.codes.length)
        }}</strong>
        <small>{{ where }}</small>
      </div>
      <button
        type="button"
        class="close"
        :aria-label="t('locationPanel.close')"
        @click="emit('close')"
      >
        ×
      </button>
    </header>
    <article v-for="row in rows" :key="row.code" :data-code="row.code">
      <h4>
        <span class="swatch" :style="{ background: colour(row.state) }" />
        <span class="code">{{ row.code }}</span>
        <span v-if="row.level !== null" class="muted">{{
          t('locationPanel.level', { level: row.level })
        }}</span>
        <span class="occupancy">{{
          row.state?.occupancy
            ? occupancyName(row.state.occupancy)
            : t(row.state ? 'locationPanel.notSaid' : 'locationPanel.noState')
        }}</span>
      </h4>
      <template v-if="row.state">
        <table v-if="row.state.items.length" class="items">
          <tr v-for="(item, i) in row.state.items" :key="i">
            <td>
              <code>{{ item.article }}</code>
              <span v-if="item.description" class="muted"> {{ item.description }}</span>
            </td>
            <td class="qty">{{ quantity(item.qty, item.unit) }}</td>
            <td v-if="item.lot" class="muted">{{ t('locationPanel.lot', { lot: item.lot }) }}</td>
          </tr>
        </table>
        <dl v-if="Object.keys(row.state.attributes).length" class="attributes">
          <template v-for="(value, key) in row.state.attributes" :key="key">
            <dt>{{ key }}</dt>
            <dd>{{ typeof value === 'object' ? JSON.stringify(value) : value }}</dd>
          </template>
        </dl>
        <p class="muted when">{{ when(row.state.updated_at) }} · {{ row.state.source }}</p>
      </template>
    </article>
    <footer>
      <span v-for="(c, name) in OCCUPANCY_COLORS" :key="name" class="key">
        <span class="swatch" :style="{ background: c }" />{{ occupancyName(name) }}
      </span>
    </footer>
  </section>
</template>

<style scoped>
.location-panel {
  position: absolute;
  right: 10px;
  top: 52px;
  z-index: 11;
  width: 300px;
  max-height: calc(100% - 120px);
  overflow-y: auto;
  padding: 8px 10px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 12px;
}

header {
  display: flex;
  gap: 6px;
  align-items: flex-start;
  margin-bottom: 6px;
}

header div {
  display: flex;
  flex: 1;
  flex-direction: column;
}

header strong {
  font-family: ui-monospace, monospace;
  font-size: 14px;
}

.close {
  border: none;
  background: none;
  font-size: 16px;
  cursor: pointer;
}

article {
  padding: 6px 0;
  border-top: 1px solid var(--fm-border);
}

h4 {
  display: flex;
  gap: 6px;
  align-items: center;
  margin: 0 0 4px;
  font-size: 12px;
  font-weight: 600;
}

.code {
  font-family: ui-monospace, monospace;
}

.occupancy {
  margin-left: auto;
  font-weight: normal;
}

.swatch {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 2px;
  margin-right: 3px;
}

.items {
  width: 100%;
  border-collapse: collapse;
}

.items td {
  padding: 1px 4px 1px 0;
  vertical-align: top;
}

.qty {
  text-align: right;
  white-space: nowrap;
}

.attributes {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 1px 8px;
  margin: 4px 0;
}

.attributes dt {
  color: var(--fm-muted);
}

.attributes dd {
  margin: 0;
}

.when {
  margin: 2px 0 0;
}

.muted {
  color: var(--fm-muted);
}

footer {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 10px;
  padding-top: 6px;
  border-top: 1px solid var(--fm-border);
  color: var(--fm-muted);
}

.key {
  display: inline-flex;
  align-items: center;
}
</style>
