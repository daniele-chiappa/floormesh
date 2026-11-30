<script setup lang="ts">
/**
 * A stairs or a ramp, selected (ADR-0064): how wide it is, a ramp's slope as built, and who
 * takes it, by each profile of the map (ADR-0066). Its other properties are in the
 * properties' panel.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { VerticalInfo } from '@floormesh/contracts'
import { percent, type EditorItem } from '@floormesh/engine/editor'
import HelpLink from '@/components/HelpLink.vue'
import { formatNumber } from '@/lib/format'
import type { RouteProfile } from '@/lib/routes'
import VerticalTakes from './VerticalTakes.vue'

const props = defineProps<{
  item: EditorItem
  info: VerticalInfo | null
  profiles: readonly RouteProfile[]
}>()

const { t } = useI18n()

const ramp = computed(() => props.item.properties.generator === 'ramp')
const width = computed(() => {
  const said = props.item.properties.width
  return props.info?.width ?? (typeof said === 'number' ? said : null)
})
</script>

<template>
  <section class="flight" :aria-label="ramp ? t('flightPanel.ramp') : t('flightPanel.stairs')">
    <div class="section-head">
      <h2>{{ ramp ? t('flightPanel.ramp') : t('flightPanel.stairs') }}</h2>
      <HelpLink
        guide="editor"
        section="stairs-ramps-and-elevators"
        :topic="ramp ? t('flightPanel.ramp') : t('flightPanel.stairs')"
      />
    </div>
    <p v-if="width !== null">
      {{
        t('flightPanel.wide', {
          width: formatNumber(width, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
        })
      }}
    </p>
    <p v-if="ramp && info?.slope != null" class="slope">
      {{ t('flightPanel.slope', { slope: percent(info.slope) }) }}
    </p>
    <VerticalTakes :info="info" :profiles="profiles" />
  </section>
</template>

<style scoped>
.flight {
  display: grid;
  gap: 0.5rem;
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.flight h2 {
  margin: 0;
  font-size: 14px;
}

.flight p {
  margin: 0;
}
</style>
