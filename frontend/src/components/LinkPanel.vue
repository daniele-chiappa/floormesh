<script setup lang="ts">
/**
 * A link's window (iteration 11, DN1): a cable or a relation, its two ends with their
 * ports and the ports' state, a button to each end's window, and the cable's
 * attributes. Its link widget's `popup` template, when it has one, replaces the
 * summary. With `links:edit`, a cable's route opens in the cable editor.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Engine, WidgetLibrary } from '@floormesh/engine'
import { formatNumber } from '@/lib/format'
import { linkView } from '@/lib/link-window'
import { currentLocale } from '@/i18n'
import { renderTemplate } from '@/lib/templates'

const props = defineProps<{
  engine: Engine
  linkId: string
  widgets: WidgetLibrary | undefined
  /** Changes when entities change: their status and their ports' are shown. */
  version: number
  canEdit: boolean
}>()
const emit = defineEmits<{ openEntity: [id: string]; edit: [id: string] }>()
const { t } = useI18n()

const shown = computed(() => {
  void props.version
  const link = props.engine.link(props.linkId)
  return link ? { link, view: linkView(link, (id) => props.engine.entity(id)) } : null
})

const custom = computed(() => {
  const found = shown.value
  const file = found?.link.widget.templates.popup
  const source = file && props.widgets?.file(found.link.widget.widget, file)
  return found && source !== undefined && source !== null
    ? renderTemplate(source, found.view, currentLocale())
    : null
})

const attributes = computed(() => Object.entries(shown.value?.view.attributes ?? {}))

function text(value: unknown): string {
  if (value === null || value === undefined) return '—'
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}
</script>

<template>
  <div v-if="shown" class="link-panel" :data-link="shown.view.id">
    <!-- eslint-disable-next-line vue/no-v-html -- rendered by Mustache, sanitized by DOMPurify -->
    <div v-if="custom !== null" class="template" v-html="custom" />
    <dl v-else class="summary">
      <dt>{{ t('linkPanel.kind') }}</dt>
      <dd>
        {{
          shown.view.origin === 'relation'
            ? t('linkPanel.relation', { kind: shown.view.kind })
            : shown.view.kind
        }}
      </dd>
      <template v-if="shown.view.status">
        <dt>{{ t('linkPanel.status') }}</dt>
        <dd>{{ shown.view.status }}</dd>
      </template>
      <dt>{{ t('linkPanel.length') }}</dt>
      <dd>{{ formatNumber(shown.view.length, { useGrouping: false }) }} m</dd>
    </dl>

    <table class="ends">
      <tr v-for="side in [shown.view.a, shown.view.b]" :key="side.side" :data-end="side.side">
        <th>{{ side.side }}</th>
        <td>
          <button type="button" :name="`open-${side.side}`" @click="emit('openEntity', side.id)">
            {{ side.label }}
          </button>
          <span v-if="side.status" class="status" :data-status="side.status">
            {{ side.status }}
          </span>
        </td>
        <td class="port">{{ side.port ?? '' }}</td>
        <td
          class="port-state"
          :data-status="side.port_state?.status ?? ''"
          :title="side.port_state ? JSON.stringify(side.port_state) : undefined"
        >
          {{ side.port_state?.status ?? '' }}
        </td>
      </tr>
    </table>

    <dl v-if="attributes.length" class="attributes">
      <template v-for="[name, value] in attributes" :key="name">
        <dt>{{ name }}</dt>
        <dd>{{ text(value) }}</dd>
      </template>
    </dl>

    <button
      v-if="canEdit && shown.view.origin === 'link'"
      type="button"
      name="edit-route"
      @click="emit('edit', shown.view.id)"
    >
      {{ t('linkPanel.editRoute') }}
    </button>
  </div>
  <p v-else class="gone">{{ t('linkPanel.gone') }}</p>
</template>

<style scoped>
.link-panel {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 13px;
}

dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 10px;
  margin: 0;
}

dt {
  color: var(--fm-muted);
}

dd {
  margin: 0;
}

.ends {
  border-collapse: collapse;
}

.ends th {
  width: 1.5em;
  color: var(--fm-muted);
  text-align: left;
}

.ends td {
  padding: 2px 6px 2px 0;
}

.ends button {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  font: inherit;
  cursor: pointer;
}

.status,
.port {
  color: var(--fm-muted);
}

.status {
  margin-left: 6px;
}

[data-status='down'],
[data-status='offline'],
[data-status='error'] {
  color: var(--fm-error);
  font-weight: 600;
}

[data-status='up'] {
  color: var(--fm-ok, #1a7f37);
}

.gone {
  color: var(--fm-muted);
}
</style>
