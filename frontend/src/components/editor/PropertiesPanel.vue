<script setup lang="ts">
/**
 * The selected shapes' properties, typed by their generator: a zone's type,
 * a wall's height and thickness, a rack's levels and bays, a fixture's widget and
 * placement, a door's size, leaves and devices (ADR-0022). Edits go through
 * the editor's history, so they can be undone.
 */
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  commands,
  formatArea,
  formatLength,
  measure,
  insideFace,
  segmentCount,
  type EditorController,
} from '@floormesh/engine/editor'
import type { WallType } from '@floormesh/contracts'
import type { DrawKind, EditorItem } from '@floormesh/engine/editor'
import { codeSettingsOf, layoutOf } from '@floormesh/engine/racks'
import {
  FIELDS,
  fieldFallback,
  fieldLabel,
  formatSources,
  optionLabel,
  parseField,
  parseSources,
  PRESETS,
  drawnAs as asPreset,
  SOURCE_ROLES,
  ZONE_TYPES,
  wallTypeName,
  type PropertyField,
} from '@/lib/sketch-layers'
import HelpLink from '@/components/HelpLink.vue'
import RackCodes from './RackCodes.vue'
import WallHeights from './WallHeights.vue'

const props = defineProps<{
  editor: EditorController
  items: EditorItem[]
  widgets: string[]
  /** Ids of live entities, to suggest a door's devices. */
  entities?: string[]
  /** Ids of the floor's zones, to name a zone's place. */
  zones?: string[]
  /** Ids of the floor's buildings, for an area to be one's (ADR-0062). */
  buildings?: string[]
  /** Areas united into zones of a use (ADR-0062); why not, or `null` when done. */
  unite?: (ids: string[], use: string, name: string | null, gap: number) => Promise<string | null>
  /** The device roles of station widgets (ADR-0025), by widget id. */
  stationRoles?: Record<string, string[]>
  /** The map's kinds of walls (ADR-0062). */
  wallTypes?: readonly WallType[]
}>()

const { t, te } = useI18n()

/** A select's options and their labels: a wall's kind among the map's, a wall's exposed
 * bricks on its inside or its outside face when it is a building's. */
function choices(field: PropertyField): {
  options: readonly string[]
  labels: Record<string, string>
} {
  if (field.type === 'walltype') {
    const types = props.wallTypes ?? []
    return {
      options: ['', ...types.map((type) => type.id)],
      labels: {
        '': t('propertiesPanel.none'),
        ...Object.fromEntries(types.map((type) => [type.id, wallTypeName(type)])),
      },
    }
  }
  const options = field.options ?? []
  const labels = Object.fromEntries(
    options.map((option) => [option, optionLabel(generator.value, field, option)]),
  )
  if (field.key === 'finish_on' && single.value) {
    const inside = insideFace(props.editor.document, single.value)
    if (inside) {
      labels[inside] = t('propertiesPanel.insideFace')
      labels[inside === 'left' ? 'right' : 'left'] = t('propertiesPanel.outsideFace')
    }
  }
  return { options, labels }
}

/** A device's role in the interface's language: a door's; a station's as its widget says. */
const roleName = (role: string) =>
  te(`propertiesPanel.roles.${role}`) ? t(`propertiesPanel.roles.${role}`) : role

/** Why a building could not be made, in the interface's language (the engine says it in
 * English). */
const BUILDING_PROBLEMS: Record<string, string> = {
  'Select walls only.': 'propertiesPanel.problems.wallsOnly',
  'Some of these walls are a building’s already.': 'propertiesPanel.problems.inBuilding',
  'These walls do not close one ring.': 'propertiesPanel.problems.noRing',
}

/** Whether a wall's kind has exposed bricks, for which faces show them. */
function bricked(item: EditorItem): boolean {
  return (props.wallTypes ?? []).some((t) => t.id === item.properties.type && t.finish === 'brick')
}

const OPENINGS = ['door', 'gate', 'sectional-door', 'window']

const generator = computed(() => {
  const kinds = new Set(props.items.map((i) => i.properties.generator ?? ''))
  return kinds.size === 1 ? [...kinds][0]! : null
})
/** The roles of the selected shape's devices: a door's, or a station fixture's. */
const roles = computed<readonly string[]>(() => {
  if (OPENINGS.includes(generator.value ?? '')) return SOURCE_ROLES
  const widget = single.value?.properties.widget
  return (typeof widget === 'string' && props.stationRoles?.[widget]) || []
})
const fields = computed<PropertyField[]>(() =>
  [
    { key: 'name', type: 'text' } as PropertyField,
    ...(generator.value ? (FIELDS[generator.value] ?? []) : []),
    ...(generator.value === 'fixture' && roles.value.length
      ? [{ key: 'sources', type: 'sources' } as PropertyField]
      : []),
  ]
    .filter((field) => !field.when || props.items.every((item) => field.when!(item.properties)))
    .filter((field) => field.key !== 'finish_on' || props.items.every(bricked)),
)
/**
 * What an empty field shows: its fallback, and for a building's name, what the interface
 * calls a building with none, by its number (ADR-0062's amendment).
 */
function placeholderOf(field: PropertyField): string {
  const number = single.value?.properties.number
  if (field.key === 'name' && generator.value === 'building' && number !== undefined)
    return t('propertiesPanel.buildingName', { number: String(number) })
  return fieldFallback(generator.value, field)
}
/** A rack with bays and a code pattern: its codes, slot by slot (ADR-0040). */
const coded = computed(
  () =>
    single.value?.properties.generator === 'rack' &&
    layoutOf(single.value.properties) !== null &&
    codeSettingsOf(single.value.properties) !== null,
)
const single = computed(() => (props.items.length === 1 ? props.items[0]! : null))
/** A wall of more than one segment, each of which may say its height (iteration 19). */
const segmented = computed(() => {
  const item = single.value
  return item?.properties.generator === 'wall' && (segmentCount(item) ?? 0) > 1 ? item : null
})
const measures = computed(() => (single.value ? measure(single.value.geometry) : null))

function value(field: PropertyField): string {
  const values = new Set(props.items.map((i) => i.properties[field.key]))
  if (values.size !== 1) return ''
  const [v] = [...values]
  return v === undefined || v === null ? '' : String(v)
}

function mixed(field: PropertyField): boolean {
  return new Set(props.items.map((i) => i.properties[field.key])).size > 1
}

function edit(field: PropertyField, raw: string): void {
  const ids = props.items.map((i) => i.id)
  const parsed = parseField(field, raw)
  const patch: Record<string, unknown> = { [field.key]: parsed }
  const history = props.editor.history
  const document = props.editor.document
  history.execute(
    commands.setProperties(document, ids, patch, `properties:${ids.join(',')}:${field.key}`),
  )
  // A zone drawn on `zone:<type>` moves to the layer of its new type.
  if (field.key === 'type' && typeof parsed === 'string') {
    for (const item of props.items) {
      const layer = item.properties.layer
      if (/^zone[:_-]/.test(layer) && layer !== `zone:${parsed}`) {
        history.execute(commands.setProperties(document, [item.id], { layer: `zone:${parsed}` }))
      }
    }
  }
}

const done = () => props.editor.history.seal()

/** Walls drawn before the Wall tool, made a building (ADR-0062). */
const adoptable = computed(
  () =>
    props.items.length > 0 &&
    props.items.every(
      (i) =>
        i.properties.generator === 'wall' && i.geometry.type !== 'Point' && !i.properties.building,
    ),
)
const buildingProblem = ref<string | null>(null)
watch(
  () => props.items.map((i) => i.id).join(),
  () => (buildingProblem.value = null),
)

function makeBuilding(): void {
  const problem = props.editor.makeBuilding(props.items.map((i) => i.id))
  const key = problem === null ? undefined : BUILDING_PROBLEMS[problem]
  buildingProblem.value = key ? t(key) : problem
}

/** The building the selection is part of: selected whole, moved, turned (ADR-0062). */
const building = computed(() => {
  void props.items
  return props.editor.selectedBuilding
})
const shift = reactive({ x: '', y: '', degrees: '' })
const number = (raw: string) => (raw.trim() === '' ? 0 : Number(raw.replace(',', '.')))
const shiftValid = computed(
  () =>
    [shift.x, shift.y, shift.degrees].every((raw) => Number.isFinite(number(raw))) &&
    [shift.x, shift.y, shift.degrees].some((raw) => number(raw) !== 0),
)

/** Rooms, floors, buildings and zones, united into a copy as zones of a use (ADR-0062). */
const AREAS = new Set(['zone', 'floor', 'building'])
const areas = computed(() =>
  props.items.filter(
    (i) => i.geometry.type === 'Polygon' && AREAS.has(i.properties.generator ?? ''),
  ),
)
const union = reactive({ use: 'agv', name: '', gap: '0.5', busy: false, problem: '' })
async function makeUnion(): Promise<void> {
  const gap = Number(union.gap.replace(',', '.'))
  if (!props.unite || !union.use.trim() || !(gap >= 0 && gap <= 5)) return
  union.busy = true
  union.problem = ''
  try {
    const ids = areas.value.map((i) => i.id)
    union.problem = (await props.unite(ids, union.use.trim(), union.name.trim() || null, gap)) ?? ''
  } finally {
    union.busy = false
  }
}

function moveBuilding(): void {
  if (!building.value || !shiftValid.value) return
  if (
    props.editor.moveBuilding(
      building.value,
      number(shift.x),
      number(shift.y),
      number(shift.degrees),
    )
  )
    Object.assign(shift, { x: '', y: '', degrees: '' })
}

const KINDS: Record<string, DrawKind> = { Polygon: 'polygon', LineString: 'line', Point: 'point' }
/** What every selected shape can be drawn as (iteration 15): an outline a zone, a floor,
 * walls or a rack; a line walls or a door. Objects need a widget chosen: not offered. */
const drawAs = computed(() =>
  PRESETS.filter(
    (p) =>
      p.generator !== 'fixture' &&
      props.items.every((i) => p.kinds.includes(KINDS[i.geometry.type] ?? 'point')),
  ),
)
/** The preset the selected shapes are drawn as, when they all are the same one. */
const drawnAs = computed(() => {
  const found = new Set(
    props.items.map(
      (i) =>
        PRESETS.find(
          (p) => p.layer === i.properties.layer && p.generator === i.properties.generator,
        )?.id ?? '',
    ),
  )
  return found.size === 1 ? [...found][0]! : ''
})

/** Draw the selected shapes as another preset, in one undoable step: what the former
 * generator read goes, the id and the name stay. */
function setDrawAs(id: string): void {
  const preset = PRESETS.find((p) => p.id === id)
  if (!preset) return
  const after = props.items.map((item) => ({
    ...item,
    properties: asPreset({ ...item.properties, id: item.id }, preset) as EditorItem['properties'],
  }))
  props.editor.history.execute(new commands.Replace(`Draw as ${preset.label}`, props.items, after))
}

const sources = computed(() =>
  single.value ? parseSources(single.value.properties.sources, roles.value) : {},
)

function editSource(role: string, raw: string): void {
  const item = single.value
  if (!item) return
  const next = formatSources({ ...sources.value, [role]: raw }, roles.value)
  props.editor.history.execute(
    commands.setProperties(
      props.editor.document,
      [item.id],
      { sources: next },
      `sources:${item.id}:${role}`,
    ),
  )
}

/** A door drawn as a line, the other way round: its front, where it opens, changes side. */
const flippable = computed(
  () =>
    single.value !== null &&
    OPENINGS.includes(single.value.properties.generator ?? '') &&
    single.value.geometry.type === 'LineString',
)

function flip(): void {
  const item = single.value
  if (!item || item.geometry.type !== 'LineString') return
  const reversed: EditorItem = {
    ...item,
    geometry: {
      type: 'LineString',
      coordinates: [...item.geometry.coordinates].reverse() as typeof item.geometry.coordinates,
    },
  }
  props.editor.history.execute(new commands.Replace('Flip the opening', [item], [reversed]))
}

/** Stairs or a ramp, by their walking line: they climb from its start (ADR-0064). */
const reversible = computed(
  () =>
    single.value !== null &&
    ['stairs', 'ramp'].includes(single.value.properties.generator ?? '') &&
    single.value.geometry.type === 'LineString',
)

/** Stairs or a ramp climbing from the other end, where they are: a line drawn by an
 * edge keeps to the same side. */
function reverse(): void {
  const item = single.value
  if (!item || item.geometry.type !== 'LineString') return
  const side = item.properties.side
  const turned = side === 'left' ? 'right' : side === 'right' ? 'left' : side
  const reversed: EditorItem = {
    ...item,
    geometry: {
      type: 'LineString',
      coordinates: [...item.geometry.coordinates].reverse() as typeof item.geometry.coordinates,
    },
    properties: { ...item.properties, ...(turned !== undefined ? { side: turned } : {}) },
  }
  const what = item.properties.generator === 'ramp' ? 'ramp' : 'stairs'
  props.editor.history.execute(new commands.Replace(`Reverse the ${what}`, [item], [reversed]))
}

const newId = ref('')
const idProblem = computed(() => {
  const item = single.value
  if (!item || !commands.renameProblem(props.editor.document, item.id, newId.value)) return null
  const taken = props.editor.document.get(newId.value)
  return taken
    ? t('propertiesPanel.idTaken', { id: newId.value })
    : t('propertiesPanel.idCharacters')
})
watch(single, (item) => (newId.value = item?.id ?? ''), { immediate: true })

/** Give the shape another id (views filter zones by id; ids are unique across maps). */
function renameItem(): void {
  const item = single.value
  if (!item || idProblem.value) return
  const to = newId.value.trim()
  if (props.editor.history.execute(commands.rename(props.editor.document, item.id, to))) {
    props.editor.selection.set([to])
  }
}
</script>

<template>
  <aside class="panel properties" :aria-label="t('propertiesPanel.label')">
    <div class="section-head">
      <h2>{{ t('propertiesPanel.label') }}</h2>
      <HelpLink guide="editor" section="drawing" :topic="t('propertiesPanel.label')" />
    </div>
    <p v-if="!items.length" class="muted">{{ t('propertiesPanel.empty') }}</p>
    <template v-else>
      <p class="muted">
        <template v-if="single">
          <code>{{ single.id }}</code> · {{ single.properties.layer }}
          <span v-if="single.properties.generator"> · {{ single.properties.generator }}</span>
        </template>
        <template v-else>{{
          t('propertiesPanel.selected', { n: items.length }, items.length)
        }}</template>
      </p>
      <label v-if="drawAs.length" class="field draw-as">
        {{ t('propertiesPanel.drawAs') }}
        <select
          name="prop-draw-as"
          :value="drawnAs"
          @change="setDrawAs(($event.target as HTMLSelectElement).value)"
        >
          <option v-if="!drawnAs" value="" disabled>
            {{ items.length > 1 ? t('propertiesPanel.mixed') : t('propertiesPanel.asItIs') }}
          </option>
          <option v-for="p in drawAs" :key="p.id" :value="p.id">
            {{ te(`presets.${p.id}`) ? t(`presets.${p.id}`) : p.label }}
          </option>
        </select>
      </label>
      <form v-if="single" class="field rename" @submit.prevent="renameItem">
        <label>
          {{ t('propertiesPanel.id') }}
          <span class="row">
            <input v-model="newId" name="prop-id" spellcheck="false" @blur="renameItem" />
          </span>
        </label>
        <small v-if="idProblem" class="error">{{ idProblem }}</small>
      </form>
      <p v-if="measures && single?.geometry.type !== 'Point'" class="measures">
        <template v-if="measures.area !== null">
          {{
            t('propertiesPanel.area', {
              area: formatArea(measures.area),
              length: formatLength(measures.length),
            })
          }}
        </template>
        <template v-else>{{
          t('propertiesPanel.length', { length: formatLength(measures.length) })
        }}</template>
      </p>
      <button v-if="flippable" type="button" name="flip-opening" @click="flip">
        {{ t('propertiesPanel.flip') }}
      </button>
      <button v-if="reversible" type="button" name="reverse-stairs" @click="reverse">
        {{ t('propertiesPanel.reverse') }}
      </button>
      <datalist id="entity-ids">
        <option v-for="id in entities ?? []" :key="id" :value="id" />
      </datalist>
      <datalist id="building-ids">
        <option v-for="id in buildings ?? []" :key="id" :value="id" />
      </datalist>
      <datalist id="zone-ids">
        <option
          v-for="id in (zones ?? []).filter((z) => !items.some((i) => i.id === z))"
          :key="id"
          :value="id"
        />
      </datalist>
      <template v-for="field in fields" :key="field.key">
        <fieldset v-if="field.type === 'sources'" class="field sources">
          <legend>{{ fieldLabel(generator, field) }}</legend>
          <label v-for="role in roles" :key="role"
            >{{ roleName(role) }}
            <input
              :name="`prop-source-${role}`"
              list="entity-ids"
              :disabled="!single"
              :value="sources[role] ?? ''"
              :placeholder="t('propertiesPanel.entity')"
              @change="editSource(role, ($event.target as HTMLInputElement).value)"
          /></label>
        </fieldset>
        <label v-else class="field">
          <span
            >{{ fieldLabel(generator, field)
            }}<span v-if="field.unit" class="muted">{{ ` (${field.unit})` }}</span></span
          >
          <select
            v-if="field.type === 'select' || field.type === 'widget' || field.type === 'walltype'"
            :name="`prop-${field.key}`"
            :value="value(field)"
            @change="edit(field, ($event.target as HTMLSelectElement).value)"
          >
            <option v-if="mixed(field)" value="" disabled>{{ t('propertiesPanel.mixed') }}</option>
            <option
              v-for="option in field.type === 'widget' ? widgets : choices(field).options"
              :key="option"
              :value="option"
            >
              {{ choices(field).labels[option] ?? option }}
            </option>
            <option
              v-if="
                value(field) &&
                !(field.type === 'widget' ? widgets : field.options)?.includes(value(field))
              "
              :value="value(field)"
            >
              {{ value(field) }}
            </option>
          </select>
          <datalist v-if="field.suggestions" :id="`suggest-${field.key}`">
            <option v-for="option in field.suggestions" :key="option" :value="option" />
          </datalist>
          <input
            v-if="field.type !== 'select' && field.type !== 'widget' && field.type !== 'walltype'"
            :name="`prop-${field.key}`"
            :list="
              field.type === 'zone'
                ? 'zone-ids'
                : field.type === 'building'
                  ? 'building-ids'
                  : field.suggestions
                    ? `suggest-${field.key}`
                    : undefined
            "
            :type="field.type === 'number' ? 'number' : 'text'"
            :min="field.min"
            :max="field.max"
            :step="field.step ?? 'any'"
            :value="value(field)"
            :placeholder="mixed(field) ? t('propertiesPanel.mixed') : placeholderOf(field)"
            @input="edit(field, ($event.target as HTMLInputElement).value)"
            @change="done"
          />
        </label>
      </template>
      <WallHeights v-if="segmented" :editor="editor" :item="segmented" />
      <details v-if="coded && single" class="codes" open>
        <summary>{{ t('propertiesPanel.codes') }}</summary>
        <RackCodes :editor="editor" :item="single" />
      </details>
      <fieldset v-if="building" class="field building-move">
        <legend>{{ t('propertiesPanel.building.legend') }}</legend>
        <button type="button" name="select-building" @click="editor.selectBuilding()">
          {{ t('propertiesPanel.building.select') }}
        </button>
        <div class="move">
          <label
            >{{ t('propertiesPanel.building.moveX') }}
            <input v-model="shift.x" name="building-dx" inputmode="decimal" placeholder="0 m"
          /></label>
          <label
            >{{ t('propertiesPanel.building.moveY') }}
            <input v-model="shift.y" name="building-dy" inputmode="decimal" placeholder="0 m"
          /></label>
          <label
            >{{ t('propertiesPanel.building.turn') }}
            <input
              v-model="shift.degrees"
              name="building-degrees"
              inputmode="decimal"
              placeholder="0°"
          /></label>
        </div>
        <button type="button" name="move-building" :disabled="!shiftValid" @click="moveBuilding">
          {{ t('propertiesPanel.building.move') }}
        </button>
        <i18n-t keypath="propertiesPanel.building.about" tag="p" class="muted" scope="global">
          <template #comma><kbd>,</kbd></template>
          <template #period><kbd>.</kbd></template>
        </i18n-t>
      </fieldset>
      <fieldset v-if="unite && areas.length" class="field union">
        <legend>{{ t('propertiesPanel.union.legend') }}</legend>
        <datalist id="union-uses">
          <option v-for="use in ZONE_TYPES" :key="use" :value="use" />
        </datalist>
        <label
          >{{ t('propertiesPanel.union.use') }}
          <input v-model="union.use" name="union-use" list="union-uses" placeholder="agv"
        /></label>
        <label
          >{{ t('propertiesPanel.union.name') }}
          <input v-model="union.name" name="union-name" :placeholder="t('propertiesPanel.none')"
        /></label>
        <label
          >{{ t('propertiesPanel.union.gap') }} <span class="muted">{{ `(m)` }}</span>
          <input v-model="union.gap" name="union-gap" inputmode="decimal"
        /></label>
        <button
          type="button"
          name="make-union-zone"
          :disabled="union.busy || !union.use.trim()"
          @click="makeUnion"
        >
          {{ t('propertiesPanel.union.make') }}
        </button>
        <p v-if="union.problem" class="error">{{ union.problem }}</p>
        <p v-else class="muted">{{ t('propertiesPanel.union.about') }}</p>
      </fieldset>
      <div v-if="adoptable" class="building">
        <button type="button" name="make-building" @click="makeBuilding">
          {{ t('propertiesPanel.makeBuilding') }}
        </button>
        <p v-if="buildingProblem" class="error">{{ buildingProblem }}</p>
        <p v-else class="muted">{{ t('propertiesPanel.makeBuildingAbout') }}</p>
      </div>
    </template>
  </aside>
</template>

<style scoped>
.panel {
  padding: 10px 12px;
  overflow-y: auto;
  font-size: 13px;
}

h2 {
  margin: 0 0 8px;
  font-size: 14px;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 8px;
}

.rename label {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.rename .row input {
  box-sizing: border-box;
  width: 100%;
  font-family: ui-monospace, monospace;
}

.error {
  color: var(--fm-error);
}

.measures {
  margin: 4px 0 10px;
}

.muted {
  color: var(--fm-muted);
}

.sources {
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  padding: 6px 8px;
}

.building {
  display: grid;
  gap: 0.3rem;
  margin-top: 0.5rem;
}

.building p {
  margin: 0;
}

.building-move {
  display: grid;
  gap: 0.4rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  padding: 6px 8px;
  margin-top: 0.5rem;
}

.building-move .move {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 0.3rem;
}

.building-move .move label {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.building-move .move input {
  min-width: 0;
}

.building-move p {
  margin: 0;
}

.union {
  display: grid;
  gap: 0.4rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  padding: 6px 8px;
  margin-top: 0.5rem;
}

.union label {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.union p {
  margin: 0;
}

.codes summary {
  cursor: pointer;
  font-weight: 600;
  margin-bottom: 6px;
}

.sources label {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
</style>
