<script setup lang="ts">
/**
 * The states and events of a widget draft. States are conditions on the
 * entity (`status == 'error'`), merged by increasing priority; events start
 * with a bus event and last a duration or until a clearing event. Both
 * override parts (colour, effect), and may switch the popup or open it.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  defaultClearing,
  EFFECTS,
  type EditableSpec,
  EVENT_NAMES,
  type EventRule,
  eventIds,
  freeStateId,
  type PartStyle,
  type StateRule,
} from '@/lib/widget-spec'

const props = defineProps<{ spec: EditableSpec; templates: string[] }>()
const emit = defineEmits<{ spec: [spec: EditableSpec] }>()

const { t } = useI18n()

const ids = computed(() => eventIds(props.spec))

function change(edit: (next: EditableSpec) => void): void {
  const next = JSON.parse(JSON.stringify(props.spec)) as EditableSpec
  edit(next)
  emit('spec', next)
}

function rule(next: EditableSpec, kind: 'states' | 'events', index: number): StateRule | EventRule {
  return next[kind][index]!
}

function setPart(
  kind: 'states' | 'events',
  index: number,
  part: string,
  field: keyof PartStyle,
  value: string,
): void {
  change((next) => {
    const target = rule(next, kind, index)
    const parts = { ...target.parts }
    const style: PartStyle = { ...parts[part] }
    if (value && value !== 'inherit') (style as Record<string, string>)[field] = value
    else delete style[field]
    if (Object.keys(style).length) parts[part] = style
    else delete parts[part]
    target.parts = parts
  })
}

function resetPart(kind: 'states' | 'events', index: number, part: string): void {
  change((next) => {
    const target = rule(next, kind, index)
    const parts = { ...target.parts }
    delete parts[part]
    target.parts = parts
  })
}

function setPopup(kind: 'states' | 'events', index: number, file: string): void {
  change((next) => {
    const target = rule(next, kind, index)
    const templates = { ...target.templates }
    if (file) templates.popup = file
    else delete templates.popup
    target.templates = templates
  })
}

function addState(): void {
  change((next) => {
    next.states.push({ id: freeStateId(next), priority: 0, when: "status == 'error'" })
  })
}

function addEvent(): void {
  change((next) => {
    next.events.push({ on: 'zone.entered', duration: '10s' })
  })
}

function remove(kind: 'states' | 'events', index: number): void {
  change((next) => next[kind].splice(index, 1))
}

function move(kind: 'states' | 'events', index: number, by: -1 | 1): void {
  change((next) => {
    const list = next[kind] as unknown[]
    const [item] = list.splice(index, 1)
    list.splice(index + by, 0, item)
  })
}

function setLasting(index: number, until: boolean): void {
  change((next) => {
    const event = next.events[index]!
    if (until) {
      event.duration = 'until_cleared'
      if (!defaultClearing(event.on)) event.until = event.until ?? 'zone.exited'
    } else {
      event.duration = '10s'
      delete event.until
    }
  })
}

function field<T>(kind: 'states' | 'events', index: number, name: string, value: T): void {
  change((next) => {
    const target = rule(next, kind, index) as Record<string, unknown>
    if (value === '' || value === null) delete target[name]
    else target[name] = value
  })
}
</script>

<template>
  <section class="rules">
    <div class="card">
      <header>
        <h3>{{ t('widgetRules.states') }}</h3>
        <button type="button" @click="addState">{{ t('widgetRules.addState') }}</button>
      </header>
      <p class="hint">{{ t('widgetRules.statesHint') }}</p>
      <p v-if="!spec.states.length" class="muted">{{ t('widgetRules.none') }}</p>
      <article v-for="(state, i) in spec.states" :key="i" class="rule" :data-state="state.id">
        <div class="line">
          <label
            >{{ t('widgetRules.id') }}
            <input
              :value="state.id"
              name="state-id"
              pattern="[a-z][a-z0-9_\-]*"
              @change="field('states', i, 'id', ($event.target as HTMLInputElement).value.trim())"
          /></label>
          <label
            >{{ t('widgetRules.priority') }}
            <input
              type="number"
              :value="state.priority ?? 0"
              name="state-priority"
              @change="
                field('states', i, 'priority', Number(($event.target as HTMLInputElement).value))
              "
          /></label>
          <label class="grow"
            >{{ t('widgetRules.when') }}
            <input
              :value="state.when"
              name="state-when"
              placeholder="status == 'full'"
              @change="field('states', i, 'when', ($event.target as HTMLInputElement).value)"
          /></label>
          <span class="tools">
            <button
              type="button"
              :disabled="i === 0"
              :aria-label="t('widgetRules.moveUp')"
              @click="move('states', i, -1)"
            >
              ↑
            </button>
            <button
              type="button"
              :aria-label="t('widgetRules.removeState')"
              @click="remove('states', i)"
            >
              ×
            </button>
          </span>
        </div>
        <div class="line">
          <span v-for="part in spec.parts" :key="part" class="part">
            {{ part }}
            <input
              type="color"
              :value="state.parts?.[part]?.color ?? '#808080'"
              :aria-label="t('widgetRules.colourOf', { rule: state.id, part })"
              @input="
                setPart('states', i, part, 'color', ($event.target as HTMLInputElement).value)
              "
            />
            <select
              :value="state.parts?.[part]?.effect ?? 'inherit'"
              :aria-label="t('widgetRules.effectOf', { rule: state.id, part })"
              @change="
                setPart('states', i, part, 'effect', ($event.target as HTMLSelectElement).value)
              "
            >
              <option value="inherit">{{ t('widgetRules.asBase') }}</option>
              <option v-for="e in EFFECTS" :key="e" :value="e">
                {{ t(`widgetRules.effects.${e}`) }}
              </option>
            </select>
            <button
              v-if="state.parts?.[part]"
              type="button"
              :aria-label="t('widgetRules.partAsBase', { rule: state.id, part })"
              @click="resetPart('states', i, part)"
            >
              {{ t('widgetRules.reset') }}
            </button>
          </span>
          <label
            >{{ t('widgetRules.popup') }}
            <select
              :value="state.templates?.popup ?? ''"
              @change="setPopup('states', i, ($event.target as HTMLSelectElement).value)"
            >
              <option value="">{{ t('widgetRules.asBase') }}</option>
              <option v-for="t in templates" :key="t" :value="t">{{ t }}</option>
            </select></label
          >
        </div>
      </article>
    </div>

    <div class="card">
      <header>
        <h3>{{ t('widgetRules.events') }}</h3>
        <button type="button" @click="addEvent">{{ t('widgetRules.addEvent') }}</button>
      </header>
      <p class="hint">{{ t('widgetRules.eventsHint') }}</p>
      <p v-if="!spec.events.length" class="muted">{{ t('widgetRules.none') }}</p>
      <article v-for="(event, i) in spec.events" :key="i" class="rule" :data-event="ids[i]">
        <div class="line">
          <label
            >{{ t('widgetRules.on') }}
            <input
              :value="event.on"
              name="event-on"
              list="widget-event-names"
              spellcheck="false"
              @change="field('events', i, 'on', ($event.target as HTMLInputElement).value.trim())"
          /></label>
          <label
            >{{ t('widgetRules.id') }}
            <input
              :value="event.id ?? ''"
              name="event-id"
              :placeholder="`${event.on}#${i}`"
              @change="
                field('events', i, 'id', ($event.target as HTMLInputElement).value.trim() || null)
              "
          /></label>
          <label class="grow"
            >{{ t('widgetRules.when') }}
            <input
              :value="event.when ?? ''"
              name="event-when"
              placeholder="event.zone.type == 'danger'"
              @change="
                field('events', i, 'when', ($event.target as HTMLInputElement).value || null)
              "
          /></label>
          <span class="tools">
            <button
              type="button"
              :disabled="i === 0"
              :aria-label="t('widgetRules.moveUp')"
              @click="move('events', i, -1)"
            >
              ↑
            </button>
            <button
              type="button"
              :aria-label="t('widgetRules.removeEvent')"
              @click="remove('events', i)"
            >
              ×
            </button>
          </span>
        </div>
        <div class="line">
          <label class="check"
            ><input
              type="checkbox"
              name="event-until"
              :checked="event.duration === 'until_cleared'"
              @change="setLasting(i, ($event.target as HTMLInputElement).checked)"
            />
            {{ t('widgetRules.untilCleared') }}</label
          >
          <label v-if="event.duration !== 'until_cleared'"
            >{{ t('widgetRules.lasts') }}
            <input
              :value="event.duration ?? '10s'"
              name="event-duration"
              placeholder="10s"
              @change="
                field('events', i, 'duration', ($event.target as HTMLInputElement).value.trim())
              "
          /></label>
          <label v-else
            >{{ t('widgetRules.endsOn') }}
            <input
              :value="event.until ?? ''"
              name="event-clearing"
              list="widget-event-names"
              spellcheck="false"
              :placeholder="
                defaultClearing(event.on)
                  ? t('widgetRules.byDefault', { event: defaultClearing(event.on) })
                  : ''
              "
              @change="
                field(
                  'events',
                  i,
                  'until',
                  ($event.target as HTMLInputElement).value.trim() || null,
                )
              "
          /></label>
          <label
            >{{ t('widgetRules.opens') }}
            <select
              :value="event.auto_open ?? ''"
              name="event-open"
              @change="
                field('events', i, 'auto_open', ($event.target as HTMLSelectElement).value || null)
              "
            >
              <option value="">{{ t('widgetRules.opensNothing') }}</option>
              <option value="popup">{{ t('widgetRules.opensPopup') }}</option>
              <option value="tooltip">{{ t('widgetRules.opensTooltip') }}</option>
            </select></label
          >
          <label
            >{{ t('widgetRules.popup') }}
            <select
              :value="event.templates?.popup ?? ''"
              @change="setPopup('events', i, ($event.target as HTMLSelectElement).value)"
            >
              <option value="">{{ t('widgetRules.asBase') }}</option>
              <option v-for="t in templates" :key="t" :value="t">{{ t }}</option>
            </select></label
          >
        </div>
        <div class="line">
          <span v-for="part in spec.parts" :key="part" class="part">
            {{ part }}
            <input
              type="color"
              :value="event.parts?.[part]?.color ?? '#808080'"
              :aria-label="t('widgetRules.colourOf', { rule: ids[i], part })"
              @input="
                setPart('events', i, part, 'color', ($event.target as HTMLInputElement).value)
              "
            />
            <select
              :value="event.parts?.[part]?.effect ?? 'inherit'"
              :aria-label="t('widgetRules.effectOf', { rule: ids[i], part })"
              @change="
                setPart('events', i, part, 'effect', ($event.target as HTMLSelectElement).value)
              "
            >
              <option value="inherit">{{ t('widgetRules.asBase') }}</option>
              <option v-for="e in EFFECTS" :key="e" :value="e">
                {{ t(`widgetRules.effects.${e}`) }}
              </option>
            </select>
          </span>
        </div>
      </article>
      <datalist id="widget-event-names">
        <option v-for="name in EVENT_NAMES" :key="name" :value="name" />
      </datalist>
    </div>
  </section>
</template>

<style scoped>
.rules {
  display: flex;
  flex-direction: column;
  gap: 1rem;
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

h3 {
  margin: 0;
  font-size: 0.95rem;
}

.rule {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 0;
  border-top: 1px solid var(--fm-border);
}

.line {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  align-items: end;
}

label {
  display: flex;
  flex-direction: column;
  font-size: 13px;
}

label.check {
  flex-direction: row;
  gap: 4px;
  align-items: center;
}

label.grow {
  flex: 1 1 14rem;
}

.part {
  display: inline-flex;
  gap: 4px;
  align-items: center;
  font-size: 13px;
}

.tools {
  display: inline-flex;
  gap: 4px;
}

/* ↑, × and reset: a target of 24 px at least (WCAG 2.5.8). */
.tools button,
.part button {
  min-width: 24px;
  min-height: 24px;
}

.hint,
.muted {
  margin: 0.3rem 0;
  color: var(--fm-muted);
  font-size: 12px;
}
</style>
