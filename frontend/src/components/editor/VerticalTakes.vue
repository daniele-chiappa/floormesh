<script setup lang="ts">
/**
 * Who takes a stairs, a ramp or an elevator (ADR-0066): each profile of the map, and why not
 * when it does not, as the floor was last built (`NavigationInfo.verticals`).
 */
import { useI18n } from 'vue-i18n'

import type { VerticalInfo } from '@floormesh/contracts'
import { refusalText, type RouteProfile } from '@/lib/routes'

const props = defineProps<{
  /** As last built; `null`: not built yet, or not there then. */
  info: VerticalInfo | null
  profiles: readonly RouteProfile[]
}>()

const { t } = useI18n()

/** Who takes it and who does not: signs, hidden from screen readers. */
const MARKS = { takes: '✓', refused: '✗' } as const

const nameOf = (id: string) => props.profiles.find((p) => p.id === id)?.name ?? id
</script>

<template>
  <div class="takes" role="group" :aria-label="t('verticalTakes.label')">
    <h3>
      {{ t('verticalTakes.label') }} <span class="muted">{{ t('verticalTakes.asBuilt') }}</span>
    </h3>
    <ul v-if="info">
      <li
        v-for="take in info.takes"
        :key="take.profile"
        :data-profile="take.profile"
        :data-refused="take.refused ?? undefined"
      >
        <span class="mark" aria-hidden="true">{{
          take.refused ? MARKS.refused : MARKS.takes
        }}</span>
        {{ nameOf(take.profile) }}
        <span v-if="take.refused" class="muted">{{ refusalText(take.refused) }}</span>
      </li>
    </ul>
    <p v-else class="muted">{{ t('verticalTakes.build') }}</p>
  </div>
</template>

<style scoped>
.takes h3 {
  margin: 0 0 0.2rem;
  font-size: 0.85rem;
}

.takes ul {
  margin: 0;
  padding: 0;
  list-style: none;
  font-size: 0.85rem;
}

.takes li {
  display: flex;
  gap: 0.35rem;
  align-items: baseline;
}

.takes .mark {
  width: 1em;
  color: #1a7f37;
}

.takes [data-refused] .mark {
  color: #b42318;
}

.takes p {
  margin: 0;
}

.muted {
  color: var(--fm-muted);
}
</style>
