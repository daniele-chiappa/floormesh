<script setup lang="ts">
/**
 * A widget's procedural model (ADR-0022): the generator, its parameters (from
 * its JSON Schema, each one either set here or taken from the entity), and
 * which of the widget's parts each of the generator's parts is drawn as.
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import type { Fallback, MeshGeneratorInfo } from '@floormesh/contracts'
import {
  defaultPart,
  type ParamField,
  paramFields,
  withGenerator,
  withParam,
  withPart,
  withSource,
} from '@/lib/procedural'

const props = defineProps<{
  fallback: Fallback | null
  generators: MeshGeneratorInfo[]
  /** The widget's parts. */
  parts: string[]
}>()
const emit = defineEmits<{ change: [fallback: Fallback | null] }>()
const { t } = useI18n()

const generator = computed(() =>
  props.fallback ? props.generators.find((g) => g.name === props.fallback!.generator) : undefined,
)
const fields = computed(() => (generator.value ? paramFields(generator.value) : []))

function value(field: ParamField): unknown {
  // Drafts are written by people: a fallback may come without `params`.
  return props.fallback?.params?.[field.name] ?? field.default
}

function pick(name: string): void {
  emit('change', name ? withGenerator(name) : null)
}

function set(field: ParamField, raw: string | boolean, index?: number): void {
  if (!props.fallback) return
  let next: unknown
  if (field.kind === 'boolean') next = raw
  else if (field.kind === 'number' || field.kind === 'integer')
    next = raw === '' ? undefined : Number(raw)
  else if (field.kind === 'numbers') {
    const current = [...((value(field) as number[] | null) ?? [])]
    current[index ?? 0] = Number(raw)
    next = current
  } else next = raw === '' ? undefined : raw
  emit('change', withParam(props.fallback, field.name, next))
}

function source(field: ParamField, expression: string): void {
  if (props.fallback) emit('change', withSource(props.fallback, field.name, expression))
}

function map(part: string, widgetPart: string): void {
  if (props.fallback) emit('change', withPart(props.fallback, part, widgetPart))
}
</script>

<template>
  <div class="procedural">
    <label
      >{{ t('proceduralModel.label') }}
      <select
        name="fallback"
        :value="fallback?.generator ?? ''"
        @change="pick(($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('proceduralModel.none') }}</option>
        <option v-for="g in generators" :key="g.name" :value="g.name">
          {{ g.title }} ({{ g.name }})
        </option>
      </select>
    </label>
    <template v-if="fallback && generator">
      <p class="hint">{{ generator.description }}</p>
      <fieldset class="params">
        <legend>{{ t('proceduralModel.parameters') }}</legend>
        <div v-for="field in fields" :key="field.name" class="param">
          <label v-if="field.kind === 'boolean'" class="check"
            ><input
              type="checkbox"
              :name="`param-${field.name}`"
              :checked="value(field) === true"
              @change="set(field, ($event.target as HTMLInputElement).checked)"
            />
            {{ field.title }}</label
          >
          <label v-else-if="field.kind === 'choice'"
            >{{ field.title }}
            <select
              :name="`param-${field.name}`"
              :value="value(field)"
              @change="set(field, ($event.target as HTMLSelectElement).value)"
            >
              <option v-for="o in field.options" :key="o" :value="o">{{ o }}</option>
            </select></label
          >
          <div v-else-if="field.kind === 'numbers'" class="numbers">
            <span>{{ field.title }}</span>
            <input
              v-for="i in field.length"
              :key="i"
              type="number"
              step="0.05"
              :min="field.min"
              :max="field.max"
              :name="`param-${field.name}-${i - 1}`"
              :value="(value(field) as number[] | null)?.[i - 1]"
              @change="set(field, ($event.target as HTMLInputElement).value, i - 1)"
            />
          </div>
          <label v-else
            >{{ field.title }}
            <input
              :type="field.kind === 'text' ? 'text' : 'number'"
              :step="field.kind === 'integer' ? 1 : 0.05"
              :min="field.min"
              :max="field.max"
              :name="`param-${field.name}`"
              :value="value(field)"
              @change="set(field, ($event.target as HTMLInputElement).value)"
          /></label>
          <label class="from"
            >{{ t('proceduralModel.fromEntity') }}
            <input
              :name="`param-from-${field.name}`"
              :value="fallback.params_from?.[field.name] ?? ''"
              :placeholder="t('proceduralModel.fromPlaceholder')"
              @change="source(field, ($event.target as HTMLInputElement).value)"
          /></label>
          <small v-if="field.description" class="muted">{{ field.description }}</small>
        </div>
      </fieldset>
      <fieldset class="parts">
        <legend>{{ t('proceduralModel.parts') }}</legend>
        <label v-for="part in generator.parts" :key="part"
          >{{ t('proceduralModel.drawnAs', { part }) }}
          <select
            :name="`part-${part}`"
            :value="fallback.parts?.[part] ?? ''"
            @change="map(part, ($event.target as HTMLSelectElement).value)"
          >
            <option value="">
              {{ defaultPart(part, parts) ?? t('proceduralModel.ownColour') }}
            </option>
            <option
              v-for="p in parts.filter((p) => p !== defaultPart(part, parts))"
              :key="p"
              :value="p"
            >
              {{ p }}
            </option>
          </select></label
        >
      </fieldset>
    </template>
  </div>
</template>

<style scoped>
.procedural {
  display: grid;
  gap: 0.5rem;
}

fieldset {
  display: grid;
  gap: 0.5rem;
  margin: 0;
  padding: 0.5rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.param {
  display: grid;
  gap: 0.2rem;
}

.numbers {
  display: flex;
  gap: 0.3rem;
  align-items: center;
}

.numbers input {
  width: 4.5rem;
}

.from {
  font-size: 0.85em;
}

.check {
  display: flex;
  gap: 0.4rem;
  align-items: center;
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
}

.hint,
.muted {
  color: var(--fm-muted);
}
</style>
