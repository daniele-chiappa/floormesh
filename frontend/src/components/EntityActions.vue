<script setup lang="ts">
/**
 * What people with `entities:move` can do with an entity they placed: lock or
 * unlock it, edit the attributes its widget declares, delete it (ADR-0017). A card's
 * content is written in its editor (`CardEditor.vue`), and only those who write the
 * view delete it (ADR-0038): here, it is only folded. Deleted, it says so (`deleted`) apart
 * from the message shown, which is in the reader's language.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { changeEntity, deleteEntity } from '@/api/entities'
import { ApiError } from '@/api/http'
import type { WidgetLibrary } from '@floormesh/engine'
import type { LiveEntity } from '@floormesh/contracts'
import { isCard } from '@/lib/cards'

const props = defineProps<{
  view: string
  entity: LiveEntity
  widgets: WidgetLibrary
  /** The user writes the view: a card's content is theirs. */
  writes?: boolean
}>()
const emit = defineEmits<{
  done: [message: string]
  failed: [message: string]
  /** The entity was deleted: its windows close. */
  deleted: [id: string]
}>()

const { t } = useI18n()

const editing = ref(false)
const values = ref<Record<string, string | boolean>>({})
const busy = ref(false)

const locked = computed(() => props.entity.tags.includes('locked'))
const schema = computed(
  () => props.widgets.info(props.entity.widget.widget)?.spec.attributes_schema ?? {},
)
/** A card's content is written in its editor, by its writers, who alone delete it. */
const authored = computed(() => !isCard(props.entity) || props.writes)
const fields = computed(() =>
  Object.entries(schema.value).filter(
    ([name, type]) =>
      (type === 'string' || type === 'number' || type === 'boolean' || type === 'location') &&
      (!isCard(props.entity) || name === 'collapsed'),
  ),
)

function startEditing(): void {
  values.value = Object.fromEntries(
    fields.value.map(([name, type]) => {
      const value = props.entity.attributes[name]
      return [
        name,
        type === 'boolean'
          ? value === true
          : value === undefined || value === null
            ? ''
            : String(value),
      ]
    }),
  )
  editing.value = true
}

async function run(action: () => Promise<unknown>, done: string): Promise<boolean> {
  busy.value = true
  try {
    await action()
    emit('done', done)
    return true
  } catch (error) {
    emit(
      'failed',
      error instanceof ApiError || error instanceof Error ? error.message : String(error),
    )
    return false
  } finally {
    busy.value = false
  }
}

const toggleLock = () =>
  run(
    () => changeEntity(props.view, props.entity.id, { locked: !locked.value }),
    locked.value ? t('entityActions.unlocked') : t('entityActions.locked'),
  )

function save(): Promise<boolean> {
  const attributes: Record<string, unknown> = {}
  for (const [name, type] of fields.value) {
    const raw = values.value[name]
    if (type === 'boolean') attributes[name] = raw === true
    else if (raw === '' || raw === undefined) attributes[name] = null
    else attributes[name] = type === 'number' ? Number(raw) : raw
  }
  return run(async () => {
    await changeEntity(props.view, props.entity.id, { attributes: attributes as never })
    editing.value = false
  }, t('entityActions.saved'))
}

async function remove(): Promise<void> {
  const id = props.entity.id
  if (!window.confirm(t('entityActions.confirmDelete', { id }))) return
  if (await run(() => deleteEntity(props.view, id), t('entityActions.deleted'))) {
    emit('deleted', id)
  }
}
</script>

<template>
  <div class="entity-actions">
    <form v-if="editing" class="edit" @submit.prevent="save">
      <label v-for="[name, type] in fields" :key="name">
        {{ name }}
        <input
          v-if="type === 'boolean'"
          v-model="values[name]"
          type="checkbox"
          :name="`attr-${name}`"
        />
        <input
          v-else
          v-model="values[name]"
          :type="type === 'number' ? 'number' : 'text'"
          step="any"
          :name="`attr-${name}`"
        />
      </label>
      <div class="buttons">
        <button type="submit" :disabled="busy">{{ t('entityActions.save') }}</button>
        <button type="button" @click="editing = false">{{ t('entityActions.cancel') }}</button>
      </div>
    </form>
    <div v-else class="buttons">
      <button type="button" :disabled="busy" @click="toggleLock">
        {{ locked ? t('entityActions.unlock') : t('entityActions.lock') }}
      </button>
      <button v-if="fields.length" type="button" :disabled="busy" @click="startEditing">
        {{ t('entityActions.edit') }}
      </button>
      <button v-if="authored" type="button" class="danger" :disabled="busy" @click="remove">
        {{ t('entityActions.delete') }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.entity-actions {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--fm-border);
}

.buttons {
  display: flex;
  gap: 6px;
}

.edit label {
  display: flex;
  flex-direction: column;
  margin-bottom: 6px;
  font-size: 12px;
}
</style>
