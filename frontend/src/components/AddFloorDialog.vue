<script setup lang="ts">
/**
 * «Add a floor», from the map's page and from the editor: a name and an elevation, both
 * proposed (the next number, right above the top floor); the rest is the server's and
 * `create`'s. A modal dialog: Escape closes it, the focus goes back where it was.
 */
import { nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import { proposedElevation, type FloorRow } from '@/lib/floors'

const props = defineProps<{
  floors: readonly FloorRow[]
  /** Adds the floor; its failure is shown in the dialog. */
  create: (fields: { name: string; elevation: number }) => Promise<void>
}>()

const { t } = useI18n()
const dialog = ref<HTMLDialogElement | null>(null)
const nameInput = ref<HTMLInputElement | null>(null)
const name = ref('')
const elevation = ref(0)
const busy = ref(false)
const error = ref<string | null>(null)

/** Opens it, with a name and an elevation proposed. */
async function open(): Promise<void> {
  name.value = t('floorAdd.proposedName', { n: props.floors.length })
  elevation.value = proposedElevation(props.floors)
  error.value = null
  dialog.value?.showModal()
  await nextTick()
  nameInput.value?.select()
}

async function submit(): Promise<void> {
  if (!name.value.trim() || !Number.isFinite(elevation.value)) return
  busy.value = true
  error.value = null
  try {
    await props.create({ name: name.value.trim(), elevation: elevation.value })
    dialog.value?.close()
  } catch (failure) {
    error.value = failure instanceof ApiError ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}

defineExpose({ open })
</script>

<template>
  <dialog ref="dialog" class="add-floor" aria-labelledby="add-floor-title">
    <form @submit.prevent="submit">
      <h2 id="add-floor-title">{{ t('floorAdd.title') }}</h2>
      <p class="about">{{ t('floorAdd.about') }}</p>
      <label>
        {{ t('floorAdd.name') }}
        <input ref="nameInput" v-model="name" name="floor-name" required maxlength="200" />
      </label>
      <label>
        {{ t('floorAdd.elevation') }}
        <input
          v-model.number="elevation"
          name="floor-elevation"
          type="number"
          step="any"
          required
          aria-describedby="add-floor-elevation"
        />
        <span id="add-floor-elevation" class="about">{{ t('floorAdd.elevationHelp') }}</span>
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button class="primary" type="submit" :disabled="busy">
          {{ busy ? t('floorAdd.busy') : t('floorAdd.submit') }}
        </button>
        <button type="button" :disabled="busy" @click="dialog?.close()">
          {{ t('floorAdd.cancel') }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.add-floor {
  width: min(28rem, calc(100vw - 32px));
  padding: 20px;
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  background: var(--fm-surface);
  color: var(--fm-fg);
}

.add-floor::backdrop {
  background: rgb(0 0 0 / 35%);
}

form {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

h2 {
  margin: 0;
  font-size: 18px;
}

label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 14px;
}

.about {
  margin: 0;
  color: var(--fm-muted);
  font-size: 13px;
}

.actions {
  display: flex;
  gap: 8px;
}

.error {
  margin: 0;
  color: var(--fm-error);
}
</style>
