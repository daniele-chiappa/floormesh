<script setup lang="ts">
/**
 * The Wall tool's bar (ADR-0062): what the next wall is, chosen before its first point.
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { WallType } from '@floormesh/contracts'
import type { WallSettings } from '@floormesh/engine/editor'
import HelpLink from '@/components/HelpLink.vue'
import { wallTypeName } from '@/lib/sketch-layers'

const { t } = useI18n()
const settings = defineModel<WallSettings>({ required: true })
const props = defineProps<{
  /** The map's kinds of walls: built in, then its own (ADR-0062). */
  types: readonly WallType[]
  /** Which of them are the map's own. */
  own: readonly string[]
}>()
const emit = defineEmits<{
  /** Keep a kind of wall in the map (a new one, or a new version of one). */
  'save-type': [type: WallType]
  'delete-type': [id: string]
}>()

const chosen = computed(() => props.types.find((t) => t.id === settings.value.type) ?? null)
const naming = ref<string | null>(null)

/** A kind chosen: the bar takes its values. */
function choose(id: string): void {
  const type = props.types.find((t) => t.id === id)
  if (!type) {
    settings.value = { ...settings.value, type: null }
    return
  }
  settings.value = {
    ...settings.value,
    type: type.id,
    thickness: type.thickness,
    side: type.side ?? 'centre',
    height: type.to_storey ? 'storey' : (type.height ?? 3),
  }
}

/** The bar's values kept as a kind of wall of the map, a new one or the chosen one again. */
function saveType(name: string | null): void {
  const own = chosen.value && props.own.includes(chosen.value.id) ? chosen.value : null
  const label = (name ?? own?.name ?? '').trim()
  if (!label) return
  const id =
    own?.id ??
    (label
      .toLowerCase()
      .normalize('NFD')
      .replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '') ||
      'wall-type')
  const height = settings.value.height
  emit('save-type', {
    ...chosen.value,
    id,
    name: label,
    thickness: settings.value.thickness,
    side: settings.value.side,
    to_storey: height === 'storey',
    height: height === 'storey' ? null : height,
    opacity: opacity.value < 1 ? opacity.value : null,
    keep_whole: cut.value === 'never',
    always_low: cut.value === 'always',
  })
  settings.value = { ...settings.value, type: id }
  naming.value = null
}

/** What the kind of wall saved lets show through (glass less than 1), and how a view cuts its
 * walls down (iteration 19): as the view says, never, or whenever walls are cut. */
const opacity = ref(1)
const cut = ref<'view' | 'never' | 'always'>('view')
watch(
  chosen,
  (type) => {
    opacity.value = type?.opacity ?? 1
    cut.value = type?.keep_whole ? 'never' : type?.always_low ? 'always' : 'view'
  },
  { immediate: true },
)

const SIDES: WallSettings['side'][] = ['inside', 'centre', 'outside']

const upToStorey = computed({
  get: () => settings.value.height === 'storey',
  set: (on: boolean) => (settings.value = { ...settings.value, height: on ? 'storey' : 3 }),
})

function set<K extends keyof WallSettings>(key: K, value: WallSettings[K]): void {
  settings.value = { ...settings.value, [key]: value }
}

function number(event: Event): number {
  return Number((event.target as HTMLInputElement).value)
}
</script>

<template>
  <section class="wall" :aria-label="t('wallPanel.label')">
    <div class="section-head">
      <h2>{{ t('wallPanel.label') }}</h2>
      <HelpLink guide="editor" section="walls-and-buildings" :topic="t('wallPanel.label')" />
    </div>
    <i18n-t keypath="wallPanel.about" tag="p" class="muted" scope="global">
      <template #enter
        ><kbd>{{ t('keys.enter') }}</kbd></template
      >
      <template #tab
        ><kbd>{{ `Tab` }}</kbd></template
      >
    </i18n-t>
    <label>
      {{ t('wallPanel.type') }}
      <select
        name="wall-type"
        :value="settings.type ?? ''"
        @change="choose(($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('wallPanel.none') }}</option>
        <option v-for="type in types" :key="type.id" :value="type.id">
          {{ own.includes(type.id) ? t('wallPanel.own', { name: type.name }) : wallTypeName(type) }}
        </option>
      </select>
    </label>
    <label>
      {{ t('wallPanel.thickness') }}
      <input
        name="wall-thickness"
        type="number"
        min="0.01"
        max="5"
        step="0.05"
        :value="settings.thickness"
        @change="set('thickness', number($event))"
      />
    </label>
    <label>
      <input
        name="wall-same-thickness"
        type="checkbox"
        :checked="settings.sameThickness"
        @change="set('sameThickness', ($event.target as HTMLInputElement).checked)"
      />
      {{ t('wallPanel.sameThickness') }}
    </label>
    <label>
      {{ t('wallPanel.side') }}
      <select
        name="wall-side"
        :value="settings.side"
        @change="set('side', ($event.target as HTMLSelectElement).value as WallSettings['side'])"
      >
        <option v-for="side in SIDES" :key="side" :value="side">
          {{ t(`wallPanel.sides.${side}`) }}
        </option>
      </select>
    </label>
    <label>
      <input v-model="upToStorey" name="wall-to-storey" type="checkbox" />
      {{ t('wallPanel.toStorey') }}
    </label>
    <label v-if="!upToStorey">
      {{ t('wallPanel.height') }}
      <input
        name="wall-height"
        type="number"
        min="0.1"
        max="100"
        step="0.1"
        :value="settings.height"
        @change="set('height', number($event))"
      />
    </label>
    <fieldset v-if="naming !== null || (chosen && own.includes(chosen.id))" class="kind">
      <legend>{{ t('wallPanel.asType') }}</legend>
      <label>
        {{ t('wallPanel.opacity') }}
        <input
          v-model.number="opacity"
          name="wall-type-opacity"
          type="number"
          min="0.05"
          max="1"
          step="0.05"
        />
      </label>
      <label>
        {{ t('wallPanel.inViews') }}
        <select v-model="cut" name="wall-type-cut">
          <option value="view">{{ t('wallPanel.cut.view') }}</option>
          <option value="never">{{ t('wallPanel.cut.never') }}</option>
          <option value="always">{{ t('wallPanel.cut.always') }}</option>
        </select>
      </label>
    </fieldset>
    <div class="types">
      <template v-if="naming !== null">
        <input
          v-model="naming"
          name="wall-type-name"
          :placeholder="t('wallPanel.typeName')"
          @keydown.enter.prevent="saveType(naming)"
          @keydown.escape.prevent="naming = null"
        />
        <button type="button" name="wall-type-keep" @click="saveType(naming)">
          {{ t('wallPanel.keep') }}
        </button>
      </template>
      <template v-else>
        <button type="button" name="wall-type-new" @click="naming = ''">
          {{ t('wallPanel.saveType') }}
        </button>
        <button
          v-if="chosen && own.includes(chosen.id)"
          type="button"
          name="wall-type-update"
          @click="saveType(null)"
        >
          {{ t('wallPanel.update', { name: chosen.name }) }}
        </button>
        <button
          v-if="chosen && own.includes(chosen.id)"
          type="button"
          name="wall-type-delete"
          @click="emit('delete-type', chosen.id)"
        >
          {{ t('wallPanel.delete') }}
        </button>
      </template>
    </div>
  </section>
</template>

<style scoped>
.wall {
  display: grid;
  gap: 0.5rem;
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.wall h2 {
  margin: 0;
  font-size: 14px;
}

.wall p {
  margin: 0;
}

.wall label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}

.wall .types {
  display: flex;
  flex-wrap: wrap;
  gap: 0.3rem;
}

.wall label:has(input[type='checkbox']) {
  flex-direction: row;
  align-items: center;
  gap: 0.4rem;
}
</style>
