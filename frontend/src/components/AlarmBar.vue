<script setup lang="ts">
/**
 * The alarm bar (ADR-0027): how many alarms wait for someone, by priority, and
 * the most pressing one; it opens the Alarms panel. Sound and browser
 * notifications for new ones are this browser's choice.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { AlarmOccurrence } from '@floormesh/contracts'
import { askToNotify, canNotify, notifying, setSound, soundOn } from '@/lib/alarm-signals'
import { isWaiting, PRIORITIES, PRIORITY_COLORS } from '@/lib/alarms'

const props = defineProps<{ alarms: readonly AlarmOccurrence[] }>()
const emit = defineEmits<{ open: []; locate: [alarm: AlarmOccurrence] }>()
const { t } = useI18n()

const waiting = computed(() => props.alarms.filter((a) => isWaiting(a)))
/** How many wait, by priority, with what their badges say. */
const counts = computed(() =>
  PRIORITIES.map((p) => ({
    priority: p,
    count: waiting.value.filter((a) => a.priority === p).length,
  }))
    .filter((c) => c.count > 0)
    .map((c) => {
      const named = { n: c.count, priority: t(`alarmBar.priorities.${c.priority}`) }
      return { ...c, label: t('alarmBar.count', named), title: t('alarmBar.waiting', named) }
    }),
)
const top = computed(() => waiting.value[0] ?? null)
const sound = ref(soundOn())
const notices = ref(notifying())

function toggleSound(): void {
  sound.value = !sound.value
  setSound(sound.value)
}

async function allowNotices(): Promise<void> {
  notices.value = await askToNotify()
}
</script>

<template>
  <div
    v-if="waiting.length"
    class="alarm-bar"
    role="alert"
    :data-priority="top?.priority"
    :style="{ borderColor: top ? PRIORITY_COLORS[top.priority] : undefined }"
  >
    <span
      v-for="c in counts"
      :key="c.priority"
      class="count"
      :data-priority="c.priority"
      :style="{ borderColor: PRIORITY_COLORS[c.priority] }"
      :title="c.title"
      >{{ c.label }}</span
    >
    <button v-if="top" type="button" class="top" @click="emit('locate', top)">
      <strong>{{ top.title }}</strong>
      <span v-if="top.message"> — {{ top.message }}</span>
    </button>
    <button type="button" name="open-alarms" class="open" @click="emit('open')">
      {{ t('alarmBar.open') }}
    </button>
    <button
      type="button"
      name="alarm-sound"
      :aria-pressed="sound"
      :title="sound ? t('alarmBar.mute') : t('alarmBar.unmute')"
      @click="toggleSound"
    >
      {{ sound ? t('alarmBar.soundOn') : t('alarmBar.soundOff') }}
    </button>
    <button
      v-if="canNotify() && !notices"
      type="button"
      name="alarm-notices"
      :title="t('alarmBar.notifyAbout')"
      @click="allowNotices"
    >
      {{ t('alarmBar.notify') }}
    </button>
  </div>
</template>

<style scoped>
/*
 * Centred in the band the map's bottom corners leave: right of the replay's button (its
 * anchor, `--fm-replay`, in ReplayBar.vue, whatever its language makes its width) and left of
 * the north compass (NorthCompass.vue: 12 px from the edge, 46 px wide). Narrower than its
 * content, it wraps upwards. Where anchors are not known, the button's room is estimated.
 */
.alarm-bar {
  position: absolute;
  right: 66px;
  bottom: 12px;
  left: calc(10px + 10em);
  z-index: 6;
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  width: fit-content;
  margin: 0 auto;
  padding: 4px 8px;
  border: 2px solid var(--fm-error);
  border-radius: 6px;
  background: var(--fm-surface);
  box-shadow: 0 2px 8px rgb(0 0 0 / 20%);
  font-size: 12px;
}

@supports (left: anchor(--fm-replay right)) {
  .alarm-bar {
    left: calc(anchor(--fm-replay right, 4px) + 8px);
  }
}

/* The theme's text on its surface, in light and dark (WCAG 1.4.3); the priority's colour
   on the edge, from the template: white on the high and medium ones was too faint. */
.count {
  padding: 0 6px 0 4px;
  border: 1px solid;
  border-left-width: 6px;
  border-radius: 3px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  font-weight: 600;
  white-space: nowrap;
}

/* Shortened before the bar wraps: the bar takes a line more only when this much is left. */
.top {
  flex: 1 1 8em;
  overflow: hidden;
  min-width: 0;
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-fg);
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

button {
  font-size: 11px;
  white-space: nowrap;
}

.open {
  border-color: var(--fm-accent);
  background: var(--fm-accent);
  color: var(--fm-on-accent);
}
</style>
