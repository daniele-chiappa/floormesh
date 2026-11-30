<script setup lang="ts">
/**
 * The widget library: thumbnails of the icons, search, a filter by kind.
 * Items can be picked (click) and dragged onto the map editor, which places
 * them as fixtures. With the studio's catalog (`entries`), it also tells system
 * widgets from those defined in the web client, shows drafts, and filters by
 * origin; widgets never published have no thumbnail yet.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { iconUrl, type WidgetLibrary } from '@floormesh/engine'
import type { WidgetEntry } from '@floormesh/contracts'
import { WIDGET_DRAG_TYPE } from '@/lib/sketch-layers'

const props = defineProps<{
  library: WidgetLibrary
  selected?: string | null
  /** Items can be dragged (onto the map editor). */
  draggable?: boolean
  /** Hide the built-in `generic` widget. */
  hideGeneric?: boolean
  /** The studio's catalog: origins and drafts. Link widgets are listed only with it. */
  entries?: WidgetEntry[]
}>()
const emit = defineEmits<{ select: [id: string] }>()
const { t } = useI18n()

const query = ref('')
const kind = ref('')
const origin = ref<'' | 'system' | 'custom' | 'draft'>('')

const catalog = computed(() => new Map((props.entries ?? []).map((e) => [e.id, e])))

type Badge = 'link' | 'replacesSystem' | 'custom' | 'draftOnly' | 'draft'

/** What sets a widget apart in the catalog: defined here, replacing a system one, a draft. */
function badges(entry: WidgetEntry | undefined): Badge[] {
  if (!entry) return []
  return [
    ...(entry.type === 'link' ? (['link'] as const) : []),
    ...(entry.custom ? [entry.system ? ('replacesSystem' as const) : ('custom' as const)] : []),
    ...(entry.draft !== null
      ? [entry.published === null ? ('draftOnly' as const) : ('draft' as const)]
      : []),
  ]
}

const items = computed(() =>
  [...new Set([...props.library.ids, ...catalog.value.keys()])]
    .filter((id) => !(props.hideGeneric && id === 'generic'))
    // Link widgets draw lines between entities: nothing to place (ADR-0021).
    .filter((id) => !!props.entries || props.library.info(id)?.spec.type !== 'link')
    .sort()
    .map((id) => {
      const info = props.library.ids.includes(id) ? props.library.info(id) : undefined
      const entry = catalog.value.get(id)
      const match = info?.match
      return {
        id,
        name: info?.name ?? entry?.name ?? id,
        kind: match?.kind ?? entry?.kind ?? null,
        fixtureOnly:
          !!match && id !== 'generic' && !match.kind && !match.tags_any.length && !match.where,
        icon: info ? iconUrl(props.library, id) : null,
        entry,
        badges: badges(entry),
      }
    }),
)
const kinds = computed(() =>
  [...new Set(items.value.flatMap((i) => (i.kind ? [i.kind] : [])))].sort(),
)
const shown = computed(() => {
  const q = query.value.trim().toLowerCase()
  return items.value.filter(
    (i) =>
      (!q || i.id.includes(q) || i.name.toLowerCase().includes(q)) &&
      (!kind.value || (kind.value === ':fixtures' ? i.fixtureOnly : i.kind === kind.value)) &&
      (!origin.value ||
        (origin.value === 'system' && (i.entry?.system ?? true)) ||
        (origin.value === 'custom' && i.entry?.custom) ||
        (origin.value === 'draft' && i.entry?.draft != null)),
  )
})

function dragStart(event: DragEvent, id: string): void {
  event.dataTransfer?.setData(WIDGET_DRAG_TYPE, id)
  event.dataTransfer?.setData('text/plain', id)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}
</script>

<template>
  <div class="palette">
    <div class="filters">
      <input
        v-model="query"
        name="widget-search"
        type="search"
        :placeholder="t('widgetPalette.search')"
      />
      <select v-model="kind" name="widget-kind" :aria-label="t('widgetPalette.kind')">
        <option value="">{{ t('widgetPalette.allKinds') }}</option>
        <option value=":fixtures">{{ t('widgetPalette.fixtures') }}</option>
        <option v-for="k in kinds" :key="k" :value="k">{{ k }}</option>
      </select>
      <select
        v-if="entries"
        v-model="origin"
        name="widget-origin"
        :aria-label="t('widgetPalette.origin')"
      >
        <option value="">{{ t('widgetPalette.allOrigins') }}</option>
        <option value="system">{{ t('widgetPalette.origins.system') }}</option>
        <option value="custom">{{ t('widgetPalette.origins.custom') }}</option>
        <option value="draft">{{ t('widgetPalette.origins.draft') }}</option>
      </select>
    </div>
    <ul role="listbox" :aria-label="t('widgetPalette.list')">
      <li
        v-for="item in shown"
        :key="item.id"
        role="option"
        :aria-selected="item.id === selected"
        :data-widget="item.id"
        :draggable="draggable"
        :title="draggable ? t('widgetPalette.drag', { name: item.name }) : item.name"
        @click="emit('select', item.id)"
        @dragstart="dragStart($event, item.id)"
      >
        <img v-if="item.icon" :src="item.icon" alt="" />
        <span v-else class="no-icon" />
        <span class="name">{{ item.name }}</span>
        <span class="meta">{{
          item.id === 'generic'
            ? t('widgetPalette.fallback')
            : (item.kind ?? (item.fixtureOnly ? t('widgetPalette.fixture') : ''))
        }}</span>
        <span v-for="badge in item.badges" :key="badge" class="badge" :data-badge="badge">{{
          t(`widgetPalette.badges.${badge}`)
        }}</span>
      </li>
      <li v-if="!shown.length" class="empty">{{ t('widgetPalette.none') }}</li>
    </ul>
  </div>
</template>

<style scoped>
.filters {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-bottom: 6px;
}

.filters input {
  flex: 1 1 8rem;
  min-width: 0;
}

ul {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(84px, 1fr));
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 2px;
  padding: 6px 4px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  background: var(--fm-surface);
  font-size: 12px;
  text-align: center;
  cursor: pointer;
}

li[draggable='true'] {
  cursor: grab;
}

li[aria-selected='true'] {
  border-color: var(--fm-accent);
  box-shadow: 0 0 0 1px var(--fm-accent);
}

img,
.no-icon {
  width: 40px;
  height: 40px;
}

.name {
  overflow-wrap: anywhere;
}

.meta {
  color: var(--fm-muted);
  font-size: 11px;
}

.badge {
  padding: 0 5px;
  border-radius: 999px;
  border: 1px solid var(--fm-accent);
  color: var(--fm-accent);
  font-size: 10px;
}

.no-icon {
  border: 1px dashed var(--fm-border);
  border-radius: 6px;
}

.empty {
  grid-column: 1 / -1;
  color: var(--fm-muted);
  cursor: default;
}
</style>
