<script setup lang="ts">
/**
 * An elevator's shaft, selected (ADR-0064): the floor it reaches, the floors it serves and
 * the side of its landing door: one for every floor (`door`), and the floors that differ
 * (`doors`). A side is picked by clicking it on the plan, numbered from the outline's first
 * point. Who it is for (`for`), how many people its car carries (`capacity`), and who takes
 * it, by each profile of the map (ADR-0066).
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import type { VerticalInfo } from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import type { RouteProfile } from '@/lib/routes'
import VerticalTakes from './VerticalTakes.vue'
import {
  commands,
  doorsOf,
  doorsText,
  servesOf,
  type EditorController,
  type EditorItem,
} from '@floormesh/engine/editor'

const props = defineProps<{
  editor: EditorController
  item: EditorItem
  /** The floor edited. */
  floor: string
  /** The draft's floors with their names and elevations. */
  floors: readonly { id: string; name: string | null; elevation: number }[]
  /** As the floor was last built: who takes it; `null` before. */
  info?: VerticalInfo | null
  profiles?: readonly RouteProfile[]
}>()

const { t } = useI18n()

/** Who it is for: `both` is what it says when it does not. */
const USES = ['both', 'people', 'goods'] as const

const said = computed(() => props.item.properties as Record<string, unknown>)
const nameOf = (id: string) => props.floors.find((f) => f.id === id)?.name ?? id

/** The floors above this one, nearest first: those it may reach. */
const above = computed(() => {
  const own = props.floors.find((f) => f.id === props.floor)
  return own
    ? [...props.floors]
        .filter((f) => f.elevation > own.elevation)
        .sort((a, b) => a.elevation - b.elevation)
    : []
})

/** The floors it joins, from its own up to the one it reaches, as the build's `gather`. */
const joined = computed(() => {
  const to = typeof said.value.to === 'string' && said.value.to ? said.value.to : null
  const reached = to ? above.value.find((f) => f.id === to) : above.value[0]
  if (!reached) return [props.floor]
  return [
    props.floor,
    ...above.value
      .filter((f) => f.elevation < reached.elevation || f.id === reached.id)
      .map((f) => f.id),
  ]
})

const sides = computed(() => {
  const ring = props.item.geometry.type === 'Polygon' ? props.item.geometry.coordinates[0] : []
  return Math.max(0, (ring?.length ?? 0) - 1)
})

const served = computed(() => {
  const listed = servesOf(said.value.serves)
  return listed.length >= 2 ? joined.value.filter((f) => listed.includes(f)) : joined.value
})

const everyFloor = computed(() => {
  const door = said.value.door
  return door === 'none' || door === false ? 'none' : String(door ?? 0)
})
const doors = computed(() => doorsOf(said.value.doors))

/** A floor left out would leave it serving fewer than two. */
const tooFew = ref(false)
const picking = ref<string | null>(null)

function set(patch: Record<string, unknown>): void {
  const { history, document } = props.editor
  const command = commands.setProperties(document, [props.item.id], patch)
  if (command) history.execute(command)
}

function reach(to: string): void {
  set({ to: to || undefined })
}

function serve(floor: string, on: boolean): void {
  const chosen = joined.value.filter((f) => (f === floor ? on : served.value.includes(f)))
  if (chosen.length < 2) {
    tooFew.value = true
    return
  }
  tooFew.value = false
  set({ serves: chosen.length === joined.value.length ? undefined : chosen.join(', ') })
}

/** The side of the door on every floor, or on one (`'every'` is none in particular). */
function door(floor: string | null, side: string): void {
  if (floor === null) {
    set({ door: side === '0' ? undefined : side === 'none' ? 'none' : Number(side) })
    return
  }
  const changed = new Map(doors.value)
  if (side === 'every') changed.delete(floor)
  else changed.set(floor, side)
  set({ doors: doorsText(changed) })
}

const use = computed(() =>
  said.value.for === 'people' || said.value.for === 'goods' ? said.value.for : 'both',
)

function capacity(raw: string): void {
  const value = Number(raw.trim())
  if (raw.trim() === '') set({ capacity: undefined })
  else if (Number.isInteger(value) && value >= 1 && value <= 100) set({ capacity: value })
}

async function pick(floor: string | null): Promise<void> {
  picking.value = floor ?? 'every'
  const side = await props.editor.pickSide(props.item.id)
  picking.value = null
  if (side !== null) door(floor, String(side))
}
</script>

<template>
  <section class="elevator" :aria-label="t('elevatorPanel.label')">
    <div class="section-head">
      <h2>{{ t('elevatorPanel.label') }}</h2>
      <HelpLink
        guide="editor"
        section="stairs-ramps-and-elevators"
        :topic="t('elevatorPanel.label')"
      />
    </div>
    <label
      >{{ t('elevatorPanel.upTo') }}
      <select
        name="elevator-to"
        :value="typeof said.to === 'string' ? said.to : ''"
        @change="reach(($event.target as HTMLSelectElement).value)"
      >
        <option value="">{{ t('elevatorPanel.nextUp') }}</option>
        <option v-for="f in above" :key="f.id" :value="f.id">{{ f.name ?? f.id }}</option>
      </select>
    </label>
    <fieldset v-if="joined.length > 2" class="serves">
      <legend>{{ t('elevatorPanel.serves') }}</legend>
      <label v-for="f in joined" :key="f" class="check">
        <input
          type="checkbox"
          :name="`elevator-serves-${f}`"
          :checked="served.includes(f)"
          @change="serve(f, ($event.target as HTMLInputElement).checked)"
        />
        {{ nameOf(f) }}
      </label>
    </fieldset>
    <p v-if="tooFew" class="error">{{ t('elevatorPanel.servesTwo') }}</p>
    <div class="door">
      <label
        >{{ t('elevatorPanel.door') }}
        <select
          name="elevator-door"
          :value="everyFloor"
          @change="door(null, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="s in sides" :key="s" :value="String(s - 1)">
            {{ t('elevatorPanel.side', { n: s - 1 }) }}
          </option>
          <option value="none">{{ t('elevatorPanel.none') }}</option>
        </select>
      </label>
      <button type="button" name="elevator-door-pick" @click="pick(null)">
        {{ t('elevatorPanel.pick') }}
      </button>
    </div>
    <div v-for="f in served" :key="f" class="door">
      <label
        >{{ t('elevatorPanel.on', { floor: nameOf(f) }) }}
        <select
          :name="`elevator-door-${f}`"
          :value="doors.get(f) ?? 'every'"
          @change="door(f, ($event.target as HTMLSelectElement).value)"
        >
          <option value="every">{{ t('elevatorPanel.asEvery') }}</option>
          <option v-for="s in sides" :key="s" :value="String(s - 1)">
            {{ t('elevatorPanel.side', { n: s - 1 }) }}
          </option>
          <option value="none">{{ t('elevatorPanel.none') }}</option>
        </select>
      </label>
      <button type="button" :name="`elevator-door-pick-${f}`" @click="pick(f)">
        {{ t('elevatorPanel.pick') }}
      </button>
    </div>
    <label
      >{{ t('elevatorPanel.for') }}
      <select
        name="elevator-for"
        :value="use"
        @change="
          set({
            for:
              ($event.target as HTMLSelectElement).value === 'both'
                ? undefined
                : ($event.target as HTMLSelectElement).value,
          })
        "
      >
        <option v-for="u in USES" :key="u" :value="u">{{ t(`elevatorPanel.uses.${u}`) }}</option>
      </select>
    </label>
    <label
      >{{ t('elevatorPanel.capacity') }} <span class="muted">{{ t('elevatorPanel.people') }}</span>
      <input
        name="elevator-capacity"
        inputmode="numeric"
        :value="typeof said.capacity === 'number' ? said.capacity : ''"
        :placeholder="
          info?.capacity
            ? t('elevatorPanel.asBuilt', { n: info.capacity })
            : t('elevatorPanel.byCar')
        "
        @change="capacity(($event.target as HTMLInputElement).value)"
      />
    </label>
    <VerticalTakes :info="info ?? null" :profiles="profiles ?? []" />
    <i18n-t v-if="picking" keypath="elevatorPanel.picking" tag="p" class="picking" scope="global">
      <template #escape
        ><kbd>{{ t('elevatorPanel.escape') }}</kbd></template
      >
    </i18n-t>
    <p v-else class="muted">{{ t('elevatorPanel.about') }}</p>
  </section>
</template>

<style scoped>
.elevator {
  display: grid;
  gap: 0.5rem;
  padding: 10px 12px;
  border-bottom: 1px solid var(--fm-border);
  font-size: 13px;
}

.elevator h2 {
  margin: 0;
  font-size: 14px;
}

.elevator p {
  margin: 0;
}

.elevator label {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  font-size: 0.85rem;
}

/* A box beside its words, a target of 24 px at least (WCAG 2.5.8). */
.elevator .check {
  flex-direction: row;
  align-items: center;
  min-height: 24px;
}

/* Targets of 24 px at least (WCAG 2.5.8). */
.elevator select,
.elevator input:not([type='checkbox']),
.elevator button {
  min-height: 24px;
}

.serves {
  display: grid;
  gap: 0.2rem;
  margin: 0;
  border: 1px solid var(--fm-border);
  padding: 0.3rem 0.5rem;
}

.door {
  display: flex;
  align-items: flex-end;
  gap: 0.4rem;
}

.door label {
  flex: 1;
}

.picking {
  color: var(--fm-accent, #3b7dd8);
}

.error {
  color: #b42318;
}

.muted {
  color: var(--fm-muted);
}
</style>
