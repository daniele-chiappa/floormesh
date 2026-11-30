<script setup lang="ts">
/**
 * The replay's timeline (ADR-0023), at the bottom of a live map: go back in
 * time and forth to live without reloading, play, pause, choose the speed,
 * drag to an instant; the events of the stretch shown as markers, which take
 * the replay there.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { ReplayEvent } from '@floormesh/contracts'
import { SPEEDS, type ReplayState } from '@floormesh/engine'
import { clockTime, markersOf, SPANS, type Span } from '@/lib/timeline'

const props = defineProps<{
  /** Replaying (else live). */
  replaying: boolean
  time: number | null
  state: ReplayState
  speed: number
  span: Span
  length: number
  events: ReplayEvent[]
}>()
const emit = defineEmits<{
  replay: []
  live: []
  play: []
  pause: []
  speed: [speed: (typeof SPEEDS)[number]]
  seek: [at: number, event?: ReplayEvent]
  length: [ms: number]
}>()

const { t } = useI18n()

/** Its words, once per language: the bar renders again at every frame while it plays. */
const words = computed(() => ({
  label: t('replayBar.label'),
  replay: t('replayBar.replay'),
  live: t('replayBar.live'),
  pause: t('replayBar.pause'),
  play: t('replayBar.play'),
  speed: t('replayBar.speed'),
  loading: t('replayBar.loading'),
  now: t('replayBar.now'),
  instant: t('replayBar.instant'),
  span: t('replayBar.span'),
}))
/**
 * A marker is 4 px wide: one each 4 px of the track at most, so that two may touch but never
 * cover each other (a narrow window has a short track); the events between go in one marker.
 * A track of 480 px or more keeps all 120 slots.
 */
const MARKER_PITCH = 4
const SLOTS = 120

const track = ref<HTMLElement | null>(null)
const trackWidth = ref(0)
let resizing: ResizeObserver | undefined
watch(track, (element) => {
  resizing?.disconnect()
  if (!element || typeof ResizeObserver === 'undefined') return
  resizing = new ResizeObserver(([entry]) => {
    trackWidth.value = entry?.contentRect.width ?? 0
  })
  resizing.observe(element)
})
onBeforeUnmount(() => resizing?.disconnect())

const slots = computed(() =>
  trackWidth.value > 0
    ? Math.max(1, Math.min(SLOTS, Math.floor(trackWidth.value / MARKER_PITCH)))
    : SLOTS,
)
const markers = computed(() => markersOf(props.events, props.span, slots.value))
const playing = computed(() => props.state === 'playing' || props.state === 'loading')
</script>

<template>
  <div class="replay-bar" :data-replaying="replaying" :aria-label="words.label">
    <button v-if="!replaying" type="button" name="replay" @click="emit('replay')">
      {{ words.replay }}
    </button>
    <template v-else>
      <button type="button" name="go-live" class="live" @click="emit('live')">
        {{ words.live }}
      </button>
      <button
        type="button"
        name="replay-play"
        :aria-label="playing ? words.pause : words.play"
        :disabled="state === 'ended'"
        @click="playing ? emit('pause') : emit('play')"
      >
        {{ playing ? '❚❚' : '▶' }}
      </button>
      <select
        name="replay-speed"
        :aria-label="words.speed"
        :value="speed"
        @change="
          emit(
            'speed',
            Number(($event.target as HTMLSelectElement).value) as (typeof SPEEDS)[number],
          )
        "
      >
        <option v-for="s in SPEEDS" :key="s" :value="s">{{ s }}×</option>
      </select>
      <span class="time" :data-state="state">
        {{ time !== null ? clockTime(time) : '…' }}
        <small v-if="state === 'loading'">{{ words.loading }}</small>
        <small v-else-if="state === 'ended'">{{ words.now }}</small>
      </span>
      <div ref="track" class="track">
        <input
          type="range"
          name="replay-seek"
          :aria-label="words.instant"
          :min="span.since"
          :max="span.until"
          step="1000"
          :value="time ?? span.until"
          @change="emit('seek', Number(($event.target as HTMLInputElement).value))"
        />
        <button
          v-for="m in markers"
          :key="m.left"
          type="button"
          class="marker"
          :data-type="m.events[0]!.type"
          :data-severity="m.severity"
          :data-entity="m.events[0]!.entity_id ?? ''"
          :data-count="m.events.length"
          :style="{ left: m.left }"
          :title="m.label"
          :aria-label="m.label"
          @click="emit('seek', m.at, m.events[0])"
        />
      </div>
      <select
        name="replay-span"
        :aria-label="words.span"
        :value="length"
        @change="emit('length', Number(($event.target as HTMLSelectElement).value))"
      >
        <option v-for="s in SPANS" :key="s.ms" :value="s.ms">{{ s.label }}</option>
      </select>
    </template>
    <!-- Its «?», where the page gives one. -->
    <slot />
  </div>
</template>

<style scoped>
.replay-bar {
  /* The alarm bar starts at its right (AlarmBar.vue). */
  anchor-name: --fm-replay;
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 10px;
  z-index: 10;
  display: flex;
  gap: 8px;
  align-items: center;
  padding: 4px 8px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 13px;
}

.replay-bar[data-replaying='false'] {
  right: auto;
}

.live {
  color: var(--fm-ok);
}

.time {
  font-variant-numeric: tabular-nums;
  min-width: 5.5em;
}

.time small {
  margin-left: 4px;
  color: var(--fm-muted);
}

.track {
  position: relative;
  flex: 1;
  min-width: 120px;
  height: 24px;
  display: flex;
  align-items: center;
}

.track input {
  width: 100%;
  margin: 0;
}

.marker {
  position: absolute;
  top: 0;
  width: 4px;
  height: 8px;
  margin-left: -2px;
  padding: 0;
  border: 0;
  border-radius: 1px;
  background: #378add;
  cursor: pointer;
}

.marker[data-severity='warning'] {
  background: #ef9f27;
}

.marker[data-severity='critical'] {
  z-index: 1;
  background: #e24b4a;
}
</style>
