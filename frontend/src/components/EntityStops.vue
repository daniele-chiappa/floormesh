<script setup lang="ts">
/**
 * An entity's stops of the last day (its widget has `oee`, ADR-0055): when each began,
 * how long it lasted, why. Someone who may operate the view gives a stop its reason
 * afterwards, from the reasons its widget lists (or any, without a list): the stop's
 * time moves to it. Read again when the entity's status changes.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { fetchStops, giveReason } from '@/api/entities'
import { ApiError } from '@/api/http'
import type { StopInfo, StopJournal } from '@floormesh/contracts'
import { formatTime } from '@/lib/format'

const props = defineProps<{
  view: string
  entityId: string
  /** Its status now: a change may begin or end a stop. */
  status: string | null
  /** A popup: the stop going on only, and how many there were; all of them in a window. */
  brief?: boolean
}>()
const emit = defineEmits<{ done: [message: string]; failed: [message: string] }>()

const { t } = useI18n()

const journal = ref<StopJournal | null>(null)
const busy = ref(false)
const free = ref<Record<string, string>>({})

const all = computed(() => journal.value?.stops ?? [])
const stops = computed(() => (props.brief ? all.value.filter((s) => !s.ended_at) : all.value))

async function load(): Promise<void> {
  try {
    journal.value = await fetchStops(props.view, props.entityId)
  } catch (failure) {
    if (!(failure instanceof ApiError && failure.status === 422)) throw failure
  }
}

function duration(stop: StopInfo): string {
  const minutes = Math.round(stop.seconds / 60)
  if (minutes < 1) return `${Math.round(stop.seconds)} s`
  if (minutes < 60) return `${minutes} min`
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

function time(iso: string): string {
  return formatTime(iso, { hour: '2-digit', minute: '2-digit' })
}

async function give(stop: StopInfo, reason: string): Promise<void> {
  if (!reason) return
  busy.value = true
  try {
    await giveReason(props.view, props.entityId, stop.id, reason)
    emit('done', t('entityStops.given', { time: time(stop.started_at), reason }))
    await load()
  } catch (failure) {
    emit('failed', failure instanceof Error ? failure.message : String(failure))
  } finally {
    busy.value = false
  }
}

onMounted(load)
watch(
  () => [props.entityId, props.status],
  () => void load(),
)
</script>

<template>
  <section v-if="journal" class="entity-stops" :aria-label="t('entityStops.title')">
    <h4>
      {{ t('entityStops.title') }}
      <span class="muted">{{
        brief && all.length
          ? t('entityStops.lastDayBrief', { n: all.length }, all.length)
          : t('entityStops.lastDay')
      }}</span>
    </h4>
    <p v-if="!all.length" class="muted">{{ t('entityStops.none') }}</p>
    <p v-else-if="!stops.length" class="muted">{{ t('entityStops.noneGoing') }}</p>
    <ul v-else>
      <li
        v-for="stop of stops"
        :key="stop.id"
        :data-stop="stop.id"
        :class="{ going: !stop.ended_at, short: stop.short }"
      >
        <span class="when">{{ time(stop.started_at) }}</span>
        <span class="long">{{
          stop.ended_at ? duration(stop) : t('entityStops.soFar', { duration: duration(stop) })
        }}</span>
        <template v-if="journal.can_give">
          <select
            v-if="journal.reasons.length"
            :name="`reason-${stop.id}`"
            :value="stop.reason ?? ''"
            :disabled="busy"
            @change="give(stop, ($event.target as HTMLSelectElement).value)"
          >
            <option value="" disabled>{{ t('entityStops.why') }}</option>
            <option v-for="r of journal.reasons" :key="r.id" :value="r.id">{{ r.label }}</option>
          </select>
          <form v-else class="free" @submit.prevent="give(stop, free[stop.id] ?? '')">
            <input
              v-model="free[stop.id]"
              :name="`reason-${stop.id}`"
              :placeholder="stop.label ?? t('entityStops.why')"
              maxlength="64"
            />
          </form>
        </template>
        <span v-else class="why">{{ stop.label ?? '—' }}</span>
        <span v-if="stop.given_by && stop.given_by !== 'source'" class="muted by">{{
          t('entityStops.by', { who: stop.given_by })
        }}</span>
        <span v-if="stop.short" class="muted">{{ t('entityStops.short') }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.entity-stops {
  margin-top: 0.75rem;
  font-size: 0.85rem;
}
h4 {
  margin: 0 0 0.25rem;
  font-size: 0.85rem;
}
ul {
  max-height: 11em; /* the latest few; a busy day scrolls rather than stretching its window */
  overflow-y: auto;
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 0.2rem;
}
li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}
li.going .long {
  color: var(--fm-error);
}
.when {
  font-variant-numeric: tabular-nums;
}
.long {
  min-width: 4.5rem;
}
select,
input {
  font-size: 0.85rem;
}
</style>
