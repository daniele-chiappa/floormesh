<script setup lang="ts">
/** Where north points on the screen (ADR-0059), turning with the view. */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  /** Radians counter-clockwise from up. */
  northOnScreen: number
}>()
const { t } = useI18n()

/** In whole degrees: the label is written again only when they change, not at every frame. */
const degrees = computed(() => Math.round((-props.northOnScreen * 180) / Math.PI))
const label = computed(() => t('northCompass.points', { degrees: degrees.value }))
const words = computed(() => ({ north: t('northCompass.north'), letter: t('northCompass.letter') }))
</script>

<template>
  <div
    class="compass"
    role="img"
    :aria-label="label"
    :title="words.north"
    :style="{ transform: `rotate(${-northOnScreen}rad)` }"
  >
    <svg viewBox="-12 -12 24 24" aria-hidden="true">
      <text y="-4" text-anchor="middle">{{ words.letter }}</text>
      <path class="needle" d="M0 -2 L4.5 10 L0 7.5 L-4.5 10 Z" />
    </svg>
  </div>
</template>

<style scoped>
.compass {
  position: absolute;
  right: 12px;
  bottom: 12px;
  z-index: 10;
  width: 40px;
  height: 40px;
  padding: 2px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 50%;
  pointer-events: none;
}

.compass svg {
  display: block;
  width: 100%;
  height: 100%;
}

.compass .needle {
  fill: var(--fm-error);
}

.compass text {
  fill: var(--fm-fg);
  font-size: 7px;
  font-weight: 600;
}
</style>
