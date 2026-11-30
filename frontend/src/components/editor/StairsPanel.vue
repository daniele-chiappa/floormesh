<script setup lang="ts">
/**
 * The Stairs tool's panel (ADR-0064): stairs or a ramp, how wide, where their line is, their
 * highest riser or a ramp's steepest slope, and the floor they reach; and, while they are
 * drawn, their steps or slope.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  DEFAULT_STAIRS,
  percent,
  RAMP_WIDTH,
  type StairsDrawn,
  type StairsSettings,
} from '@floormesh/engine/editor'

import HelpLink from '@/components/HelpLink.vue'
import { formatNumber } from '@/lib/format'

const { t } = useI18n()
const settings = defineModel<StairsSettings>({ required: true })

defineProps<{
  /** The floors above this one, nearest first: the floors stairs may reach. */
  above: readonly { id: string; name: string | null }[]
  /** The stairs being drawn, up to the pointer; `null` before their second point. */
  drawn: StairsDrawn | null
}>()

const SIDES: StairsSettings['side'][] = ['axis', 'left', 'right']
/** The steepest a vehicles' ramp is when it is first chosen. */
const VEHICLES = 0.15

const ramp = computed(() => settings.value.kind === 'ramp')
const forPeople = computed(() => settings.value.maxSlope <= DEFAULT_STAIRS.maxSlope + 1e-9)

/** Stairs or a ramp: the width goes to the other's when it was the default. */
function kind(chosen: StairsSettings['kind']): void {
  const widths = { stairs: DEFAULT_STAIRS.width, ramp: RAMP_WIDTH }
  const width =
    settings.value.width === widths[settings.value.kind] ? widths[chosen] : settings.value.width
  settings.value = { ...settings.value, kind: chosen, width }
}

function users(chosen: string): void {
  const maxSlope = chosen === 'vehicles' ? VEHICLES : DEFAULT_STAIRS.maxSlope
  settings.value = { ...settings.value, maxSlope }
}

function slope(raw: string): void {
  const value = Number(raw.replace(',', '.'))
  if (Number.isFinite(value) && value > 8 && value <= 100)
    settings.value = { ...settings.value, maxSlope: value / 100 }
}

function metres(raw: string, low: number, high: number): number | null {
  const value = Number(raw.replace(',', '.'))
  return Number.isFinite(value) && value >= low && value <= high ? value : null
}

function width(raw: string): void {
  const value = metres(raw, 0.5, 10)
  if (value !== null) settings.value = { ...settings.value, width: value }
}

function riser(raw: string): void {
  const value = metres(raw, 0.05, 0.3)
  if (value !== null) settings.value = { ...settings.value, riserMax: value }
}

const cm = (m: number) => `${formatNumber(Math.round(m * 1000) / 10)} cm`
const lineLength = (m: number) =>
  formatNumber(m, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
</script>

<template>
  <section class="stairs" :aria-label="t('stairsPanel.label')">
    <div class="section-head">
      <h2>{{ ramp ? t('stairsPanel.ramp') : t('stairsPanel.label') }}</h2>
      <HelpLink
        guide="editor"
        section="stairs-ramps-and-elevators"
        :topic="ramp ? t('stairsPanel.ramp') : t('stairsPanel.label')"
      />
    </div>
    <label
      >{{ t('stairsPanel.what') }}
      <select
        name="stairs-kind"
        :value="settings.kind"
        @change="kind(($event.target as HTMLSelectElement).value as StairsSettings['kind'])"
      >
        <option value="stairs">{{ t('stairsPanel.label') }}</option>
        <option value="ramp">{{ t('stairsPanel.aRamp') }}</option>
      </select>
    </label>
    <label
      >{{ t('stairsPanel.width') }} <span class="muted">{{ `(m)` }}</span>
      <input
        name="stairs-width"
        inputmode="decimal"
        :value="settings.width"
        @change="width(($event.target as HTMLInputElement).value)"
      />
    </label>
    <label
      >{{ t('stairsPanel.side') }}
      <select
        name="stairs-side"
        :value="settings.side"
        @change="
          settings = {
            ...settings,
            side: ($event.target as HTMLSelectElement).value as StairsSettings['side'],
          }
        "
      >
        <option v-for="side in SIDES" :key="side" :value="side">
          {{ t(`stairsSides.${side}`) }}
        </option>
      </select>
    </label>
    <label v-if="ramp"
      >{{ t('stairsPanel.for') }}
      <select
        name="ramp-for"
        :value="forPeople ? 'people' : 'vehicles'"
        @change="users(($event.target as HTMLSelectElement).value)"
      >
        <option value="people">{{ t('stairsPanel.people') }}</option>
        <option value="vehicles">{{ t('stairsPanel.vehicles') }}</option>
      </select>
    </label>
    <label v-if="ramp && !forPeople"
      >{{ t('stairsPanel.maxSlope') }} <span class="muted">{{ `(%)` }}</span>
      <input
        name="ramp-max-slope"
        inputmode="decimal"
        :value="percent(settings.maxSlope)"
        @change="slope(($event.target as HTMLInputElement).value)"
      />
    </label>
    <label v-else-if="!ramp"
      >{{ t('stairsPanel.riserMax') }} <span class="muted">{{ `(m)` }}</span>
      <input
        name="stairs-riser-max"
        inputmode="decimal"
        :value="settings.riserMax"
        @change="riser(($event.target as HTMLInputElement).value)"
      />
    </label>
    <label
      >{{ t('stairsPanel.to') }}
      <select
        name="stairs-to"
        :value="settings.to ?? ''"
        @change="settings = { ...settings, to: ($event.target as HTMLSelectElement).value || null }"
      >
        <option value="">{{ t('stairsPanel.nextUp') }}</option>
        <option v-for="f in above" :key="f.id" :value="f.id">{{ f.name ?? f.id }}</option>
      </select>
    </label>
    <p
      v-if="drawn && drawn.kind === 'ramp'"
      class="count"
      :class="{ warning: !drawn.ramp || drawn.ramp.steep }"
    >
      <template v-if="drawn.rise === null">{{ t('stairsPanel.noFloorAbove') }}</template>
      <template v-else-if="!drawn.ramp">{{ t('stairsPanel.noRoomToSlope') }}</template>
      <template v-else>
        {{
          t(
            'stairsPanel.slope',
            {
              slope: formatNumber(Number(percent(drawn.ramp.slope))),
              rise: cm(drawn.rise),
              n: drawn.ramp.runs.length,
            },
            drawn.ramp.runs.length,
          )
        }}
        <template v-if="drawn.ramp.steep && drawn.ramp.length !== null">
          {{ t('stairsPanel.tooSteep', { length: lineLength(drawn.ramp.length) }) }}
        </template>
      </template>
    </p>
    <p v-else-if="drawn" class="count" :class="{ warning: !drawn.stairs || drawn.stairs.steep }">
      <template v-if="drawn.rise === null">{{ t('stairsPanel.noFloorAbove') }}</template>
      <template v-else-if="!drawn.stairs">{{ t('stairsPanel.noRoomForFlight') }}</template>
      <template v-else>
        {{
          t('stairsPanel.steps', {
            n: drawn.stairs.risers,
            riser: cm(drawn.stairs.riser),
            going: cm(drawn.stairs.going),
            rise: cm(drawn.rise),
          })
        }}
        <template v-if="drawn.stairs.steep && drawn.stairs.length !== null">
          {{ t('stairsPanel.tooSteep', { length: lineLength(drawn.stairs.length) }) }}
        </template>
      </template>
    </p>
    <i18n-t keypath="stairsPanel.about" tag="p" class="muted" scope="global">
      <template #enter
        ><kbd>{{ t('keys.enter') }}</kbd></template
      >
      <template #tab
        ><kbd>{{ `Tab` }}</kbd></template
      >
    </i18n-t>
  </section>
</template>

<style scoped>
.stairs {
  display: grid;
  gap: 0.5rem;
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.stairs h2 {
  margin: 0;
  font-size: 14px;
}

.stairs p {
  margin: 0;
}

.stairs label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}

.count.warning {
  color: #b42318;
}

.muted {
  color: var(--fm-muted);
}
</style>
