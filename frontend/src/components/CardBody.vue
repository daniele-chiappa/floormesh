<script setup lang="ts">
/**
 * What a card shows (ADR-0038): its template over its title and the values the server
 * worked out, then its buttons, for people with `entities:operate`. A button acts on
 * an entity of the view, as that entity's widget offers it; one whose entity the view
 * does not show now stays, disabled. Used on the map and in the card's window.
 */
import { computed } from 'vue'

import type { Engine, WidgetLibrary } from '@floormesh/engine'
import type { LiveEntity } from '@floormesh/contracts'
import { currentLocale } from '@/i18n'
import { buttonGroups, cardHtml, cardOf } from '@/lib/cards'
import WidgetActions from './WidgetActions.vue'

const props = defineProps<{
  engine: Engine
  entityId: string
  /** Bumped by the map whenever entities change. */
  version: number
  /** The view whose widgets' actions may be run here (`entities:operate`), if any. */
  operateIn?: string | null
  /** For the labels of actions not offered now. */
  widgets?: WidgetLibrary
}>()
const emit = defineEmits<{ done: [message: string]; failed: [message: string] }>()

const entity = computed(() => {
  void props.version
  return props.engine.entity(props.entityId)
})

let shown: { entity: LiveEntity; html: string } | null = null

const html = computed(() => {
  const current = entity.value
  if (!current) return shown?.html ?? ''
  if (shown?.entity === current) return shown.html
  // The HTML comes from renderTemplate: Mustache-escaped, then sanitized by DOMPurify.
  shown = { entity: current, html: cardHtml(current, currentLocale()) }
  return shown.html
})

const groups = computed(() => {
  void props.version
  const current = entity.value
  if (!current || !props.operateIn) return []
  return buttonGroups(cardOf(current)).map(({ entity: id, buttons }) => {
    const target = props.engine.entity(id) ?? null
    const declared = target ? (props.widgets?.info(target.widget.widget)?.spec.actions ?? []) : []
    return {
      id,
      target,
      only: buttons.map(({ action, label }) => ({
        action,
        label: label || declared.find((a) => a.id === action)?.label || null,
      })),
    }
  })
})
</script>

<template>
  <div class="card-body">
    <div class="content" v-html="html" />
    <div v-if="operateIn && groups.length" class="buttons">
      <template v-for="group in groups" :key="group.id">
        <WidgetActions
          v-if="group.target"
          :view="operateIn"
          :entity="group.target"
          :only="group.only"
          :data-target="group.id"
          @done="(m) => emit('done', m)"
          @failed="(m) => emit('failed', m)"
        />
        <div v-else class="missing" :data-target="group.id">
          <button
            v-for="button in group.only"
            :key="button.action"
            type="button"
            disabled
            :title="`${group.id} is not in this view now`"
          >
            {{ button.label || button.action }}
          </button>
        </div>
      </template>
    </div>
  </div>
</template>

<style scoped>
.content :deep(h3) {
  margin: 0 0 4px;
  font-size: 14px;
}
.content :deep(dl) {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 10px;
  margin: 0;
}
.content :deep(dt) {
  color: var(--fm-muted);
}
.content :deep(dd) {
  margin: 0;
  font-variant-numeric: tabular-nums;
}
.buttons {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: 6px;
}
.buttons :deep(.widget-actions) {
  margin: 0;
  padding: 0;
  border: 0;
}
.missing {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
</style>
