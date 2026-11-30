<script setup lang="ts">
/**
 * What a window shows of an entity: its widget's template, what it contains
 * (a cabinet's switches, ADR-0021; a cabinet's front, its units and the devices in
 * them) and the slots' problems (ADR-0022), and
 * what people who may move things can do with it. A card (ADR-0038) shows its own
 * content and buttons instead of its widget's template. It renders again only when
 * the entity or its contents change; an entity gone from the view keeps what
 * it showed last. The storage locations it names (attributes of type `location`,
 * ADR-0040) link to the map; who is assigned to it now (`assigned`, ADR-0041) is listed
 * as the view shows people: names, or pseudonyms. An entity with an `asset_id` has an
 * Asset tab too: its Asset Administration Shell (ADR-0049). An entity that produces
 * (`oee`, ADR-0055) lists its stops of the last day, to give them their reasons.
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { slotOf, slotProblems, type Engine, type WidgetLibrary } from '@floormesh/engine'
import type { LiveEntity } from '@floormesh/contracts'
import { isCard } from '@/lib/cards'
import { currentLocale } from '@/i18n'
import { renderTemplate } from '@/lib/templates'
import CabinetFront from './CabinetFront.vue'
import CardBody from './CardBody.vue'
import CardEditor from './CardEditor.vue'
import EntityActions from './EntityActions.vue'
import EntityAsset from './EntityAsset.vue'
import EntityMessages from './EntityMessages.vue'
import EntityStops from './EntityStops.vue'
import WidgetActions from './WidgetActions.vue'
import { formatTime } from '@/lib/format'

const props = defineProps<{
  engine: Engine
  entityId: string
  template: string
  widgets: WidgetLibrary
  /** Bumped by the map whenever entities change. */
  version: number
  /** The view whose entities may be changed here (`entities:move`), if any. */
  actionsIn: string | null
  /** The view whose widgets' actions may be run here (`entities:operate`), if any. */
  operateIn?: string | null
  /** The view whose entities' journals of messages may be read here, if any. */
  journalIn?: string | null
  /** In the popup a click opens: lists kept short (all of them in a window). */
  brief?: boolean
  /** The instant replayed (ms), when replaying: the journal until then. */
  journalUntil?: number | null
  /** The view whose cards may be written here (write access to it), if any. */
  writesIn?: string | null
  /** The view whose entities' Asset Administration Shells may be read here, if any. */
  assetIn?: string | null
}>()
const emit = defineEmits<{
  done: [message: string]
  failed: [message: string]
  /** The entity was deleted here: its windows close. */
  deleted: [id: string]
  /** Show this storage location on the map. */
  showLocation: [code: string]
}>()

const { t } = useI18n()

const entity = computed(() => {
  void props.version
  return props.engine.entity(props.entityId)
})

let shown: { entity: LiveEntity; template: string; html: string } | null = null

const html = computed(() => {
  const current = entity.value
  if (!current) return shown?.html ?? ''
  if (shown && shown.entity === current && shown.template === props.template) return shown.html
  const file = current.widget.templates[props.template]
  const source = file ? props.widgets.file(current.widget.widget, file) : undefined
  // The HTML comes from renderTemplate: Mustache-escaped, then sanitized by DOMPurify.
  const rendered = source !== undefined ? renderTemplate(source, current, currentLocale()) : ''
  shown = { entity: current, template: props.template, html: rendered }
  return rendered
})

/** The storage locations its attributes name (type `location`): a vehicle's target. */
const locations = computed(() => {
  const current = entity.value
  if (!current) return []
  const schema = props.widgets.info(current.widget.widget)?.spec.attributes_schema ?? {}
  return Object.entries(schema).flatMap(([name, type]) => {
    const code = current.attributes[name]
    return type === 'location' && typeof code === 'string' && code ? [{ name, code }] : []
  })
})

/** Who is assigned to it now, as the server shows them to this view. */
const assigned = computed(() => {
  const value = entity.value?.attributes.assigned
  return Array.isArray(value) ? value.filter((p): p is string => typeof p === 'string') : []
})

/** Its widget says how it produces (`oee`, ADR-0055): its stops are listed. */
const produces = computed(() => {
  const current = entity.value
  return !!current && !!props.widgets.info(current.widget.widget)?.spec.oee
})
/** Its asset has a shell to look for (ADR-0049): the Asset tab. */
const hasAsset = computed(() => {
  const asset = entity.value?.attributes.asset_id
  return !!props.assetIn && typeof asset === 'string' && asset !== ''
})
const tab = ref<'now' | 'asset'>('now')
watch(
  () => props.entityId,
  () => (tab.value = 'now'),
)

const card = computed(() => isCard(entity.value))
/** Its writers are editing the card. */
const editing = ref(false)

function saved(message: string): void {
  editing.value = false
  emit('done', message)
}

/** The view in which this entity may be changed by hand: a card's writers may too. */
const changesIn = computed(() =>
  entity.value?.manual ? (props.actionsIn ?? (card.value ? props.writesIn : null) ?? null) : null,
)

const children = computed(() => {
  void props.version
  return entity.value ? props.engine.children(props.entityId) : []
})

/** The view's cabinets, where a device of this one may go. */
const cabinets = computed(() => {
  void props.version
  if (!entity.value?.widget.view3d.slots) return []
  return [...props.engine.model.entities.values()]
    .map((tracked) => tracked.entity)
    .filter((e) => e.widget.view3d.slots)
    .sort((a, b) => a.id.localeCompare(b.id))
})

const slotWarnings = computed(() => {
  const slots = entity.value?.widget.view3d.slots
  if (!slots) return []
  const uses = children.value.map(slotOf).filter((u) => u !== null)
  return slotProblems(uses, slots.count)
})

function slotLabel(child: LiveEntity): string {
  const use = slotOf(child)
  if (!use) return ''
  return use.units > 1 ? `U${use.slot}–U${use.slot + use.units - 1}` : `U${use.slot}`
}
</script>

<template>
  <div class="entity-panel">
    <p
      v-if="entity?.presence?.offline_since"
      class="silent"
      :class="{ expected: entity.presence.expected }"
      role="status"
    >
      {{
        t(entity.presence.expected ? 'entityPanel.silent' : 'entityPanel.silentUnexpected', {
          time: formatTime(entity.presence.offline_since),
        })
      }}
    </p>
    <div v-if="hasAsset" class="tabs" role="tablist">
      <button
        type="button"
        role="tab"
        name="tab-now"
        :aria-selected="tab === 'now'"
        @click="tab = 'now'"
      >
        {{ t('entityPanel.now') }}
      </button>
      <button
        type="button"
        role="tab"
        name="tab-asset"
        :aria-selected="tab === 'asset'"
        @click="tab = 'asset'"
      >
        {{ t('entityPanel.asset') }}
      </button>
    </div>
    <EntityAsset
      v-if="hasAsset && tab === 'asset' && assetIn"
      :view="assetIn"
      :entity-id="entityId"
    />
    <template v-else>
      <CardEditor
        v-if="card && editing && writesIn"
        :engine="engine"
        :entity-id="entityId"
        :version="version"
        :view="writesIn"
        :widgets="widgets"
        @saved="saved"
        @close="editing = false"
      />
      <CardBody
        v-else-if="card"
        :engine="engine"
        :entity-id="entityId"
        :version="version"
        :operate-in="operateIn"
        :widgets="widgets"
        @done="(m) => emit('done', m)"
        @failed="(m) => emit('failed', m)"
      />
      <div v-else class="content" v-html="html" />
      <p v-if="assigned.length" class="assigned">
        <span class="muted">{{ t('entityPanel.assigned') }}</span> {{ assigned.join(', ') }}
      </p>
      <ul v-if="locations.length" class="locations" :aria-label="t('entityPanel.locations')">
        <li v-for="l in locations" :key="l.name" :data-location="l.code">
          <span class="muted">{{ l.name }}</span>
          <code>{{ l.code }}</code>
          <button type="button" class="link" @click="emit('showLocation', l.code)">
            {{ t('entityPanel.showOnMap') }}
          </button>
        </li>
      </ul>
      <CabinetFront
        v-if="entity?.widget.view3d.slots"
        :cabinet="entity"
        :devices="children"
        :cabinets="cabinets"
        :move-in="actionsIn"
        @done="(m) => emit('done', m)"
        @failed="(m) => emit('failed', m)"
      />
      <ul v-else-if="children.length" class="children" :aria-label="t('entityPanel.inside')">
        <li
          v-for="child in children"
          :key="child.id"
          :data-child="child.id"
          :data-severity="child.widget.severity ?? ''"
        >
          <span class="dot" />
          <strong>{{ child.id }}</strong>
          <span v-if="slotLabel(child)" class="slot">{{ slotLabel(child) }}</span>
          <span class="muted">{{ [child.kind, child.status].filter(Boolean).join(' · ') }}</span>
        </li>
      </ul>
      <ul v-if="slotWarnings.length" class="slot-warnings" role="alert">
        <li v-for="w in slotWarnings" :key="w">{{ w }}</li>
      </ul>
      <EntityMessages
        v-if="journalIn && entity"
        :view="journalIn"
        :entity-id="entity.id"
        :until="journalUntil"
      />
      <EntityStops
        v-if="journalIn && entity && produces && journalUntil == null"
        :view="journalIn"
        :entity-id="entity.id"
        :status="entity.status"
        :brief="brief"
        @done="(m) => emit('done', m)"
        @failed="(m) => emit('failed', m)"
      />
      <WidgetActions
        v-if="operateIn && !card && entity?.widget.actions?.length"
        :view="operateIn"
        :entity="entity"
        @done="(m) => emit('done', m)"
        @failed="(m) => emit('failed', m)"
      />
      <button
        v-if="card && writesIn && !editing && entity?.manual"
        type="button"
        name="card-edit"
        class="card-edit"
        @click="editing = true"
      >
        {{ t('entityPanel.editCard') }}
      </button>
      <EntityActions
        v-if="changesIn && entity"
        :view="changesIn"
        :entity="entity"
        :widgets="widgets"
        :writes="!!writesIn"
        @done="(m) => emit('done', m)"
        @failed="(m) => emit('failed', m)"
        @deleted="(id) => emit('deleted', id)"
      />
    </template>
  </div>
</template>

<style scoped>
.tabs {
  display: flex;
  gap: 2px;
  margin: 0 0 6px;
  border-bottom: 1px solid var(--fm-border);
}

.tabs button {
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  padding: 2px 8px;
  border: none;
  border-bottom: 2px solid transparent;
  border-radius: 0;
  background: none;
  color: var(--fm-muted);
  font-size: 12px;
  cursor: pointer;
}

.tabs button[aria-selected='true'] {
  border-bottom-color: var(--fm-accent);
  color: var(--fm-fg);
}

.assigned {
  margin: 6px 0 0;
  font-size: 12px;
}

.locations {
  margin: 6px 0 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
}

.locations li {
  display: flex;
  gap: 6px;
  align-items: baseline;
}

.locations .link {
  margin-left: auto;
  padding: 0;
  border: none;
  background: none;
  color: var(--fm-accent);
  font-size: 12px;
  cursor: pointer;
}

.card-edit {
  margin-top: 8px;
  font-size: 12px;
}

.silent {
  margin: 0 0 6px;
  color: var(--fm-muted);
  font-size: 12px;
}

.silent.expected {
  color: var(--fm-error);
  font-weight: 600;
}

.content :deep(h3) {
  margin: 0 0 6px;
  font-size: 14px;
}

.content :deep(.alert) {
  color: var(--fm-error);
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
}

.content :deep(p) {
  margin: 0 0 6px;
}

.slot {
  font-variant-numeric: tabular-nums;
  color: var(--fm-muted);
}

.slot-warnings {
  margin: 0.3rem 0 0;
  padding-left: 1rem;
  color: #b3261e;
  font-size: 0.85em;
}

.children {
  margin: 6px 0 0;
  padding: 6px 0 0;
  border-top: 1px solid var(--fm-border);
  list-style: none;
  font-size: 12px;
}

.children li {
  display: flex;
  gap: 6px;
  align-items: center;
}

.children .dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #5d6773;
}

.children [data-severity='critical'] .dot {
  background: #e24b4a;
}

.children [data-severity='warning'] .dot {
  background: #ef9f27;
}

.children [data-severity='info'] .dot {
  background: #378add;
}
</style>
