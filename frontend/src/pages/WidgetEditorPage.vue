<script setup lang="ts">
/**
 * The widget studio's editor: the draft of a widget defined in the web client.
 * The definition is edited in a form or as YAML, kept in sync, checked against
 * the published JSON Schema as you type and by the server when saved (files,
 * parts, expressions); the draft's problems say what keeps it from being
 * published. The icon's shapes are put in parts by clicking them. Saving sends
 * the changed files, then the definition, with the draft's ETag: if someone
 * else saved in between, reload or overwrite.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'

import { ApiError } from '@/api/http'
import {
  deleteFile,
  draftFileUrl,
  fetchCatalog,
  fetchDraft,
  publishWidget,
  putFile,
  putSpec,
} from '@/api/widgets'
import HelpLink from '@/components/HelpLink.vue'
import WidgetIconEditor from '@/components/widgets/WidgetIconEditor.vue'
import WidgetRulesEditor from '@/components/widgets/WidgetRulesEditor.vue'
import WidgetSimulator from '@/components/widgets/WidgetSimulator.vue'
import WidgetTemplatesEditor from '@/components/widgets/WidgetTemplatesEditor.vue'
import type { WidgetDraft } from '@floormesh/contracts'
import { parseYaml, toYaml, validate } from '@/lib/documents'
import { renameInIcon } from '@/lib/svg-parts'
import {
  ATTRIBUTE_TYPES,
  blankSample,
  document,
  editable,
  isLinkWidget,
  removePart,
  renamePart,
  splitList,
  validPart,
  type AttributeType,
  type EditableSpec,
} from '@/lib/widget-spec'

type Tab = 'form' | 'icon' | 'rules' | 'templates' | 'yaml'
/** The tabs, in their order. */
const TABS: readonly Tab[] = ['form', 'icon', 'rules', 'templates', 'yaml']
/** Codes written in sentences: not words to translate. */
const CODES = { part: 'data-part', move: 'entities:move' }

const { t } = useI18n()
const route = useRoute()
const widgetId = computed(() => String(route.params.id))

const draft = ref<WidgetDraft | null>(null)
const spec = ref<EditableSpec | null>(null)
const saved = ref('')
const tab = ref<Tab>('form')
/** The base icon as edited, and as saved. */
const icon = ref<{ name: string; text: string | null; saved: string | null } | null>(null)
/** Files chosen but not uploaded yet (a model, templates), by name. */
const pending = ref<Record<string, Blob>>({})
/** The sample entity of the simulator and of template previews. */
const sample = ref(blankSample())
const yamlText = ref('')
const yamlError = ref<string | null>(null)
const error = ref<string | null>(null)
const notice = ref<string | null>(null)
const conflict = ref(false)
const busy = ref(false)
const newPart = ref('')
const newAttribute = ref({ name: '', type: 'number' as AttributeType })

const current = computed(() => (spec.value ? document(spec.value) : null))
const linkWidget = computed(() => !!spec.value && isLinkWidget(spec.value))
/** Link widgets have no tabs: they are edited as YAML. */
const tabbed = computed(() => !!spec.value && !linkWidget.value)
const specDirty = computed(
  () => current.value !== null && JSON.stringify(current.value) !== saved.value,
)
const iconDirty = computed(() => !!icon.value && icon.value.text !== icon.value.saved)
const dirty = computed(
  () => specDirty.value || iconDirty.value || Object.keys(pending.value).length > 0,
)
const schemaProblems = computed(() => (current.value ? validate('WidgetSpec', current.value) : []))
/** The draft's files, and those chosen but not saved yet. */
const files = computed(() =>
  [
    ...new Set([...(draft.value?.files.map((f) => f.name) ?? []), ...Object.keys(pending.value)]),
  ].sort(),
)
const svgFiles = computed(() => files.value.filter((f) => f.toLowerCase().endsWith('.svg')))
const templateFiles = computed(() => files.value.filter((f) => /\.(html?|mustache|txt)$/i.test(f)))

function listModel(get: () => string[], set: (values: string[]) => void) {
  return computed({ get: () => get().join(', '), set: (text: string) => set(splitList(text)) })
}
const tagsAny = listModel(
  () => spec.value?.match.tags_any ?? [],
  (v) => spec.value && (spec.value.match.tags_any = v),
)
const within = listModel(
  () => spec.value?.interaction?.within ?? [],
  (v) => spec.value?.interaction && (spec.value.interaction.within = v),
)
const floors = listModel(
  () => spec.value?.interaction?.floors ?? [],
  (v) => spec.value?.interaction && (spec.value.interaction.floors = v),
)
const movable = computed({
  get: () => !!spec.value?.interaction,
  set: (on: boolean) => {
    if (!spec.value) return
    spec.value.interaction = on
      ? { draggable: true, rotatable: false, snap: 0, within: [], floors: [], create: false }
      : null
  },
})
const size = computed<[number, number]>(() => spec.value?.base.view2d.size ?? [1, 1])

function setSize(index: 0 | 1, value: number): void {
  if (!spec.value) return
  const next: [number, number] = [...size.value]
  next[index] = value
  spec.value.base.view2d.size = next
}

function setTemplate(name: 'popup' | 'tooltip', file: string): void {
  if (!spec.value) return
  const templates = { ...spec.value.base.templates }
  if (file) templates[name] = file
  else delete templates[name]
  spec.value.base.templates = templates
}

function load(fresh: WidgetDraft): void {
  draft.value = fresh
  spec.value = editable(fresh.spec as Record<string, unknown>)
  saved.value = JSON.stringify(document(spec.value))
  yamlText.value = toYaml(document(spec.value))
  conflict.value = false
  pending.value = {}
  // Link widgets are edited as YAML for now: the form knows icons and parts.
  if (linkWidget.value) tab.value = 'yaml'
  void loadIcon(spec.value.base.view2d.icon ?? null)
}

/** The draft's icon file as text, to tag its shapes. */
async function loadIcon(name: string | null): Promise<void> {
  const fresh = draft.value
  if (!name || !fresh || !fresh.files.some((f) => f.name === name)) {
    icon.value = name ? { name, text: null, saved: null } : null
    return
  }
  const response = await fetch(draftFileUrl(widgetId.value, name, fresh.etag), {
    credentials: 'same-origin',
  })
  const text = response.ok ? await response.text() : null
  icon.value = { name, text, saved: text }
}

watch(
  () => spec.value?.base.view2d.icon,
  (name) => {
    if (name && name !== icon.value?.name && !iconDirty.value) void loadIcon(name)
  },
)

/** A system widget never made one's own: it has no draft to edit. */
const systemOnly = ref(false)

async function reload(): Promise<void> {
  error.value = null
  try {
    const entry = (await fetchCatalog()).widgets.find((w) => w.id === widgetId.value)
    systemOnly.value = !!entry?.system && !entry.custom
    if (systemOnly.value) return // the server would refuse its draft
    load(await fetchDraft(widgetId.value))
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : String(failure)
  }
}

async function save(overwrite = false): Promise<void> {
  if (!current.value || !draft.value) return
  busy.value = true
  error.value = null
  notice.value = null
  try {
    let latest = draft.value
    const tag = () => (overwrite ? undefined : latest.etag)
    const files: [string, Blob][] = Object.entries(pending.value)
    if (iconDirty.value && icon.value?.text) {
      files.unshift([icon.value.name, new Blob([icon.value.text], { type: 'image/svg+xml' })])
    }
    for (const [name, data] of files) latest = await putFile(widgetId.value, name, data, tag())
    if (specDirty.value || !files.length) {
      latest = await putSpec(widgetId.value, current.value, tag())
    }
    load(latest)
    notice.value = draft.value?.problems.length
      ? t('widgetEditor.savedNotYet')
      : t('widgetEditor.saved')
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 412) conflict.value = true
    error.value = failure instanceof Error ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}

/** Delete a saved file of the draft (after saving the rest). */
async function removeFile(name: string): Promise<void> {
  if (dirty.value) {
    error.value = t('widgetEditor.saveBeforeDelete')
    return
  }
  if (!draft.value || !window.confirm(t('widgetEditor.deleteAsk', { name }))) return
  busy.value = true
  error.value = null
  try {
    load(await deleteFile(widgetId.value, name, draft.value.etag))
    notice.value = t('widgetEditor.deleted', { name })
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 412) conflict.value = true
    error.value = failure instanceof Error ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}

async function publish(): Promise<void> {
  busy.value = true
  error.value = null
  try {
    const entry = await publishWidget(widgetId.value)
    notice.value = t('widgetEditor.published', { version: entry.published })
    await reload()
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : String(failure)
  } finally {
    busy.value = false
  }
}

function showTab(next: Tab): void {
  if (next === 'yaml' && current.value) {
    yamlText.value = toYaml(current.value)
    yamlError.value = null
  }
  tab.value = next
}

/** The arrows, Home and End move between the tabs and show the one reached (WAI-ARIA). */
function moveTab(event: KeyboardEvent): void {
  const at = TABS.indexOf(tab.value)
  const moves: Record<string, number | undefined> = {
    ArrowRight: at + 1,
    ArrowLeft: at - 1,
    Home: 0,
    End: TABS.length - 1,
  }
  const to = moves[event.key]
  if (to === undefined) return
  event.preventDefault()
  const next = TABS[(to + TABS.length) % TABS.length]!
  showTab(next)
  ;(event.currentTarget as HTMLElement).querySelector<HTMLElement>(`[data-tab="${next}"]`)?.focus()
}

/** YAML edits replace the definition as soon as they parse. */
watch(yamlText, (text) => {
  if (tab.value !== 'yaml') return
  const parsed = parseYaml(text)
  if (parsed.error) {
    yamlError.value = parsed.error
    return
  }
  if (!parsed.value || typeof parsed.value !== 'object' || Array.isArray(parsed.value)) {
    yamlError.value = t('widgetEditor.yaml.notMapping')
    return
  }
  yamlError.value = null
  spec.value = editable({ ...(parsed.value as Record<string, unknown>), id: widgetId.value })
})

function addPart(): void {
  const name = newPart.value.trim()
  if (!spec.value || !validPart(name) || spec.value.parts.includes(name)) return
  spec.value.parts = [...spec.value.parts, name]
  newPart.value = ''
}

function rename(from: string, event: Event): void {
  const to = (event.target as HTMLInputElement).value.trim()
  if (!spec.value || to === from) return
  if (!validPart(to) || spec.value.parts.includes(to)) {
    ;(event.target as HTMLInputElement).value = from
    return
  }
  spec.value = renamePart(spec.value, from, to)
  if (icon.value?.text) icon.value.text = renameInIcon(icon.value.text, from, to)
}

function dropPart(part: string): void {
  if (!spec.value) return
  spec.value = removePart(spec.value, part)
  if (icon.value?.text) icon.value.text = renameInIcon(icon.value.text, part, null)
}

function addAttribute(): void {
  const { name, type } = newAttribute.value
  if (!spec.value || !name.trim()) return
  spec.value.attributes_schema = { ...spec.value.attributes_schema, [name.trim()]: type }
  newAttribute.value = { name: '', type: 'number' }
}

function dropAttribute(name: string): void {
  if (!spec.value) return
  const rest = { ...spec.value.attributes_schema }
  delete rest[name]
  spec.value.attributes_schema = rest
}

onMounted(reload)
</script>

<template>
  <main class="page widget-editor">
    <header class="title">
      <div>
        <p class="muted crumb">
          <RouterLink to="/widgets">{{ t('titles.widgets') }}</RouterLink> /
        </p>
        <div class="section-head">
          <h1>{{ spec?.name || widgetId }}</h1>
          <HelpLink guide="widgets" section="the-studio" :topic="t('titles.widgetEdit')" />
        </div>
        <p v-if="draft" class="muted">
          <code>{{ widgetId }}</code> · {{ t('widgetEditor.draft', { n: draft.version.number }) }}
          <span v-if="dirty"> · {{ t('widgetEditor.unsaved') }}</span>
        </p>
      </div>
      <div class="buttons">
        <button type="button" :disabled="busy || !dirty" @click="save()">
          {{ t('widgetEditor.save') }}
        </button>
        <button
          type="button"
          :disabled="busy || dirty || !draft || draft.problems.length > 0"
          :title="dirty ? t('widgetEditor.saveFirst') : ''"
          @click="publish"
        >
          {{ t('widgetEditor.publish') }}
        </button>
      </div>
    </header>

    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <i18n-t
      v-if="systemOnly"
      keypath="widgetEditor.system.text"
      tag="p"
      class="muted"
      role="status"
      scope="global"
    >
      <template #id
        ><code>{{ widgetId }}</code></template
      >
      <template #page
        ><RouterLink :to="{ name: 'widgets' }">{{
          t('widgetEditor.system.page')
        }}</RouterLink></template
      >
    </i18n-t>
    <p v-if="conflict" class="conflict" role="alert">
      {{ t('widgetEditor.conflict.text') }}
      <button type="button" @click="reload">{{ t('widgetEditor.conflict.reload') }}</button>
      <button type="button" @click="save(true)">{{ t('widgetEditor.conflict.overwrite') }}</button>
    </p>
    <p v-if="notice" class="notice" role="status">{{ notice }}</p>
    <ul
      v-if="schemaProblems.length"
      class="problems"
      :aria-label="t('widgetEditor.problems.definitionLabel')"
    >
      <li v-for="p in schemaProblems" :key="p.path + p.message">
        <code>{{ p.path || t('widgetEditor.problems.definition') }}</code
        >: {{ p.message }}
      </li>
    </ul>
    <ul
      v-if="draft?.problems.length"
      class="problems"
      :aria-label="t('widgetEditor.problems.draftLabel')"
    >
      <li v-for="p in draft.problems" :key="p">{{ p }}</li>
    </ul>

    <p v-if="linkWidget" class="muted">{{ t('widgetEditor.linkWidget') }}</p>
    <div v-if="tabbed" class="tabs" role="tablist" @keydown="moveTab">
      <button
        v-for="name in TABS"
        :id="`widget-tab-${name}`"
        :key="name"
        type="button"
        role="tab"
        :data-tab="name"
        :aria-selected="tab === name"
        aria-controls="widget-tab-panel"
        :tabindex="tab === name ? 0 : -1"
        @click="showTab(name)"
      >
        {{ t(`widgetEditor.tabs.${name}`) }}
      </button>
    </div>

    <div
      v-if="spec"
      id="widget-tab-panel"
      :role="tabbed ? 'tabpanel' : undefined"
      :aria-labelledby="tabbed ? `widget-tab-${tab}` : undefined"
    >
      <form v-if="spec && tab === 'form'" class="card form" @submit.prevent="save()">
        <fieldset>
          <legend>{{ t('widgetEditor.general.legend') }}</legend>
          <label
            >{{ t('widgetEditor.general.name') }} <input v-model="spec.name" name="name"
          /></label>
          <label
            >{{ t('widgetEditor.general.version') }}
            <input v-model="spec.version" name="version" placeholder="0.1.0"
          /></label>
        </fieldset>

        <fieldset>
          <legend>{{ t('widgetEditor.draws.legend') }}</legend>
          <label
            >{{ t('widgetEditor.draws.kind') }}
            <input
              v-model="spec.match.kind"
              name="kind"
              :placeholder="t('widgetEditor.draws.kindPlaceholder')"
          /></label>
          <label
            >{{ t('widgetEditor.draws.tags') }}
            <input
              v-model="tagsAny"
              name="tags-any"
              :placeholder="t('widgetEditor.draws.tagsPlaceholder')"
          /></label>
          <label class="wide"
            >{{ t('widgetEditor.draws.where') }}
            <input
              v-model="spec.match.where"
              name="where"
              :placeholder="t('widgetEditor.draws.wherePlaceholder')"
          /></label>
          <p class="hint">{{ t('widgetEditor.draws.hint') }}</p>
        </fieldset>

        <fieldset>
          <legend>{{ t('widgetEditor.attributes.legend') }}</legend>
          <table class="list-table attributes">
            <tbody>
              <tr v-for="(type, name) in spec.attributes_schema" :key="name" :data-attribute="name">
                <td>
                  <code>{{ name }}</code>
                </td>
                <td>
                  <select
                    v-model="spec.attributes_schema[name]"
                    :aria-label="t('widgetEditor.attributes.type', { name })"
                  >
                    <option v-for="option in ATTRIBUTE_TYPES" :key="option" :value="option">
                      {{ option }}
                    </option>
                  </select>
                </td>
                <td>
                  <button type="button" @click="dropAttribute(String(name))">
                    {{ t('widgetEditor.attributes.remove') }}
                  </button>
                </td>
              </tr>
              <tr>
                <td>
                  <input
                    v-model="newAttribute.name"
                    name="attribute-name"
                    :placeholder="t('widgetEditor.attributes.name')"
                  />
                </td>
                <td>
                  <select
                    v-model="newAttribute.type"
                    name="attribute-type"
                    :aria-label="t('widgetEditor.attributes.newType')"
                  >
                    <option v-for="option in ATTRIBUTE_TYPES" :key="option" :value="option">
                      {{ option }}
                    </option>
                  </select>
                </td>
                <td>
                  <button type="button" @click="addAttribute">
                    {{ t('widgetEditor.attributes.add') }}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </fieldset>

        <fieldset>
          <legend>{{ t('widgetEditor.parts.legend') }}</legend>
          <ul class="parts">
            <li v-for="part in spec.parts" :key="part" :data-part="part">
              <input
                :value="part"
                :aria-label="t('widgetEditor.parts.part', { part })"
                @change="rename(part, $event)"
              />
              <button
                type="button"
                :aria-label="t('widgetEditor.parts.remove', { part })"
                @click="dropPart(part)"
              >
                ×
              </button>
            </li>
            <li>
              <input
                v-model="newPart"
                name="new-part"
                :placeholder="t('widgetEditor.parts.new')"
                @keydown.enter.prevent="addPart"
              />
              <button type="button" @click="addPart">{{ t('widgetEditor.parts.add') }}</button>
            </li>
          </ul>
          <i18n-t keypath="widgetEditor.parts.hint" tag="p" class="hint" scope="global">
            <template #attribute
              ><code>{{ CODES.part }}</code></template
            >
          </i18n-t>
        </fieldset>

        <fieldset>
          <legend>{{ t('widgetEditor.look.legend') }}</legend>
          <label
            >{{ t('widgetEditor.look.icon') }}
            <select v-model="spec.base.view2d.icon" name="icon">
              <option v-for="f in svgFiles" :key="f" :value="f">{{ f }}</option>
            </select></label
          >
          <label
            >{{ t('widgetEditor.look.length') }}
            <input
              type="number"
              min="0.05"
              step="0.05"
              name="length"
              :value="size[0]"
              @change="setSize(0, Number(($event.target as HTMLInputElement).value))"
          /></label>
          <label
            >{{ t('widgetEditor.look.width') }}
            <input
              type="number"
              min="0.05"
              step="0.05"
              name="width"
              :value="size[1]"
              @change="setSize(1, Number(($event.target as HTMLInputElement).value))"
          /></label>
          <label class="check"
            ><input v-model="spec.base.view2d.rotate" type="checkbox" name="rotate" />
            {{ t('widgetEditor.look.rotate') }}</label
          >
          <label
            >{{ t('widgetEditor.look.trail') }}
            <input
              v-model="spec.base.view2d.trail"
              name="trail"
              :placeholder="t('widgetEditor.look.trailPlaceholder')"
          /></label>
          <label
            >{{ t('widgetEditor.look.opacity') }}
            <input
              v-model.number="spec.base.view2d.opacity"
              type="number"
              min="0"
              max="1"
              step="0.05"
              name="opacity"
          /></label>
          <label
            >{{ t('widgetEditor.look.badge') }}
            <select
              name="badge"
              :value="spec.base.view2d.badge ?? ''"
              @change="spec.base.view2d.badge = ($event.target as HTMLSelectElement).value || null"
            >
              <option value="">{{ t('widgetEditor.look.noBadge') }}</option>
              <option v-for="f in svgFiles" :key="f" :value="f">{{ f }}</option>
            </select></label
          >
          <label
            >{{ t('widgetEditor.look.popup') }}
            <select
              name="popup"
              :value="spec.base.templates?.popup ?? ''"
              @change="setTemplate('popup', ($event.target as HTMLSelectElement).value)"
            >
              <option value="">{{ t('widgetEditor.look.noPopup') }}</option>
              <option v-for="f in templateFiles" :key="f" :value="f">{{ f }}</option>
            </select></label
          >
          <label
            >{{ t('widgetEditor.look.tooltip') }}
            <select
              name="tooltip"
              :value="spec.base.templates?.tooltip ?? ''"
              @change="setTemplate('tooltip', ($event.target as HTMLSelectElement).value)"
            >
              <option value="">{{ t('widgetEditor.look.noTooltip') }}</option>
              <option v-for="f in templateFiles" :key="f" :value="f">{{ f }}</option>
            </select></label
          >
        </fieldset>

        <fieldset>
          <legend>{{ t('widgetEditor.moving.legend') }}</legend>
          <label class="check"
            ><input v-model="movable" type="checkbox" name="movable" />
            <i18n-t keypath="widgetEditor.moving.movable" tag="span" scope="global">
              <template #permission
                ><code>{{ CODES.move }}</code></template
              >
            </i18n-t></label
          >
          <template v-if="spec.interaction">
            <label class="check"
              ><input v-model="spec.interaction.draggable" type="checkbox" name="draggable" />
              {{ t('widgetEditor.moving.drag') }}</label
            >
            <label class="check"
              ><input v-model="spec.interaction.rotatable" type="checkbox" name="rotatable" />
              {{ t('widgetEditor.moving.turn') }}</label
            >
            <label class="check"
              ><input v-model="spec.interaction.create" type="checkbox" name="create" />
              {{ t('widgetEditor.moving.create') }}</label
            >
            <label
              >{{ t('widgetEditor.moving.grid') }}
              <input
                v-model.number="spec.interaction.snap"
                type="number"
                min="0"
                step="0.1"
                name="snap"
            /></label>
            <label
              >{{ t('widgetEditor.moving.within') }}
              <input
                v-model="within"
                name="within"
                :placeholder="t('widgetEditor.moving.withinPlaceholder')"
            /></label>
            <label
              >{{ t('widgetEditor.moving.floors') }}
              <input
                v-model="floors"
                name="floors"
                :placeholder="t('widgetEditor.moving.floorsPlaceholder')"
            /></label>
          </template>
        </fieldset>
      </form>

      <WidgetIconEditor
        v-if="spec && draft && tab === 'icon'"
        :widget-id="widgetId"
        :draft="draft"
        :spec="spec"
        :icon="icon?.text ?? null"
        :dirty="dirty"
        @icon="(text) => icon && (icon.text = text)"
        @spec="(next) => (spec = next)"
        @file="(name, data) => (pending = { ...pending, [name]: data })"
      />

      <div v-if="spec && draft && tab === 'rules'" class="rules-tab">
        <WidgetRulesEditor
          :spec="spec"
          :templates="templateFiles"
          @spec="(next) => (spec = next)"
        />
        <WidgetSimulator
          v-model:sample="sample"
          :widget-id="widgetId"
          :draft="draft"
          :spec="spec"
        />
      </div>

      <WidgetTemplatesEditor
        v-if="spec && draft && tab === 'templates'"
        :widget-id="widgetId"
        :draft="draft"
        :spec="spec"
        :sample="sample"
        :pending="pending"
        @file="(name, data) => (pending = { ...pending, [name]: data })"
        @delete="removeFile"
      />

      <section v-if="spec && tab === 'yaml'" class="card yaml">
        <textarea
          v-model="yamlText"
          name="yaml"
          spellcheck="false"
          :aria-label="t('widgetEditor.yaml.label')"
        />
        <p v-if="yamlError" class="error" role="alert">{{ yamlError }}</p>
      </section>
    </div>
  </main>
</template>

<style scoped>
.widget-editor {
  max-width: 72rem;
}

.title {
  display: flex;
  gap: 1rem;
  align-items: flex-end;
  justify-content: space-between;
}

.title h1,
.title p {
  margin: 0;
}

.crumb a {
  display: inline-flex;
  align-items: center;
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
}

.buttons {
  display: flex;
  gap: 6px;
}

.tabs {
  display: flex;
  gap: 4px;
  margin: 1rem 0 0.5rem;
}

.tabs button,
.parts button,
.attributes button {
  min-width: 24px;
  min-height: 24px;
}

.tabs button[aria-selected='true'] {
  border-color: var(--fm-accent);
  color: var(--fm-accent);
}

.form fieldset {
  display: flex;
  flex-wrap: wrap;
  gap: 0.6rem 1rem;
  align-items: end;
  margin: 0 0 1rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.form label {
  display: flex;
  flex-direction: column;
  font-size: 13px;
}

.form label.check {
  flex-direction: row;
  gap: 4px;
  align-items: center;
  min-height: 24px;
}

.form label.wide {
  flex: 1 1 100%;
}

.hint {
  flex: 1 1 100%;
  margin: 0;
  color: var(--fm-muted);
  font-size: 12px;
}

.parts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.parts input {
  width: 8rem;
}

.problems {
  margin: 0.5rem 0;
  padding: 0.5rem 1.5rem;
  border: 1px solid var(--fm-error);
  border-radius: 6px;
  color: var(--fm-error);
}

.notice {
  color: var(--fm-ok);
}

.conflict {
  color: var(--fm-error);
}

.rules-tab {
  display: grid;
  grid-template-columns: minmax(0, 3fr) minmax(16rem, 2fr);
  gap: 1rem;
  align-items: start;
}

.rules-tab > :last-child {
  position: sticky;
  top: 1rem;
}

.yaml textarea {
  width: 100%;
  min-height: 28rem;
  font-family: ui-monospace, monospace;
  font-size: 13px;
}

.muted {
  color: var(--fm-muted);
}
</style>
