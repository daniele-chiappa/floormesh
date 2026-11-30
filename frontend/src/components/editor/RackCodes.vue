<script setup lang="ts">
/**
 * A rack's location codes, slot by slot (ADR-0040): its front, side by side, levels from
 * the top down and bays along the row from its start, as the build will name them. Codes
 * given twice are in red. A slot's code can be set by hand, or the slot left without a
 * location; those settings are kept by position (`codes`) and survive any change of the
 * pattern. Edits go through the editor's history.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  commands,
  primitivesOf,
  type EditorController,
  type EditorItem,
} from '@floormesh/engine/editor'
import {
  codeSettingsOf,
  parsePattern,
  PatternError,
  rackStructure,
  slotIndex,
  type Position,
} from '@floormesh/engine/racks'
import type { RackStructure } from '@floormesh/contracts'

const { t } = useI18n()
const props = defineProps<{ editor: EditorController; item: EditorItem }>()
/** A side's letter. */
const letter = (n: number) => (n === 1 ? 'A' : 'B')

const settings = computed(() => codeSettingsOf(props.item.properties))
/** The row's runs (a centre line's segments), in order, with their codes. */
const runs = computed<RackStructure[]>(() =>
  primitivesOf(props.item, 'preview')
    .map((primitive) => rackStructure(primitive.properties))
    .filter((s): s is RackStructure => s !== null),
)
const problem = computed(() => {
  try {
    if (settings.value) parsePattern(settings.value.pattern)
    return null
  } catch (error) {
    if (error instanceof PatternError) return error.message
    throw error
  }
})
const sides = computed(() => runs.value[0]?.sides ?? 1)
const levels = computed(() => runs.value[0]?.levels.length ?? 0)
const side = ref(1)

interface Cell {
  position: Position
  bay: number
  slot: number
  code: string
}

/** The slots of a level on the side shown, along the row. */
function row(level: number): Cell[] {
  const cells: Cell[] = []
  let start = 0
  for (const run of runs.value) {
    for (let bay = 0; bay < run.bays; bay++)
      for (let slot = 0; slot < run.slots; slot++) {
        const position: Position = `${start + bay + 1}/${level + 1}/${slot + 1}/${side.value}`
        const code = run.codes[slotIndex(run, bay, level, slot, side.value - 1)] ?? ''
        cells.push({ position, bay: start + bay + 1, slot: slot + 1, code })
      }
    start += run.bays
  }
  return cells
}

const rows = computed(() =>
  Array.from({ length: levels.value }, (_, i) => levels.value - 1 - i).map((level) => ({
    level: level + 1,
    cells: row(level),
  })),
)
const counts = computed(() => {
  const all = runs.value.flatMap((run) => run.codes).filter((code) => code !== '')
  const seen = new Map<string, number>()
  for (const code of all) seen.set(code, (seen.get(code) ?? 0) + 1)
  return {
    locations: all.length,
    twice: new Set([...seen].filter(([, n]) => n > 1).map(([c]) => c)),
  }
})
const positions = computed(() => settings.value?.positions ?? new Map<Position, string>())

const selected = ref<Cell | null>(null)
const draft = ref('')

function select(cell: Cell): void {
  selected.value = cell
  draft.value = cell.code
}

/** Set (a code, or `''` for no location) or forget (`null`) the selected slot's own code. */
function setCode(code: string | null): void {
  const cell = selected.value
  if (!cell) return
  const next = new Map(positions.value)
  if (code === null) next.delete(cell.position)
  else next.set(cell.position, code.trim())
  const list = [...next]
    .sort(([a], [b]) => a.localeCompare(b, undefined, { numeric: true }))
    .map(([position, value]) => `${position}=${value}`)
  props.editor.history.execute(
    commands.setProperties(
      props.editor.document,
      [props.item.id],
      { codes: list.length ? list : undefined },
      `codes:${props.item.id}:${cell.position}`,
    ),
  )
  props.editor.history.seal()
  selected.value = { ...cell, code: code === null ? cell.code : code.trim() }
}
</script>

<template>
  <div class="rack-codes">
    <p v-if="problem" class="error">{{ problem }}</p>
    <template v-else>
      <p class="muted">
        {{ t('rackCodes.locations', { n: counts.locations }, counts.locations)
        }}<template v-if="positions.size">
          · {{ t('rackCodes.byHand', { n: positions.size }) }}</template
        ><template v-if="counts.twice.size">
          ·
          <span class="error">{{ t('rackCodes.twice', { n: counts.twice.size }) }}</span></template
        >
      </p>
      <div v-if="sides === 2" class="sides" role="group" :aria-label="t('rackCodes.side')">
        <button
          v-for="n in 2"
          :key="n"
          type="button"
          :name="`codes-side-${n}`"
          :aria-pressed="side === n"
          @click="side = n"
        >
          {{ t('rackCodes.sideName', { side: letter(n) }) }}
        </button>
      </div>
      <div class="grid">
        <table>
          <tbody>
            <tr v-for="r in rows" :key="r.level">
              <th scope="row">{{ r.level }}</th>
              <td
                v-for="cell in r.cells"
                :key="cell.position"
                :data-position="cell.position"
                :class="{
                  set: positions.has(cell.position),
                  none: cell.code === '',
                  twice: counts.twice.has(cell.code),
                  selected: selected?.position === cell.position,
                }"
                :title="t('rackCodes.slot', { bay: cell.bay, level: r.level, slot: cell.slot })"
                @click="select(cell)"
              >
                {{ cell.code || '—' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <form v-if="selected" class="edit" @submit.prevent="setCode(draft)">
        <label>
          {{
            sides === 2
              ? t('rackCodes.slotOnSide', {
                  bay: selected.bay,
                  level: selected.position.split('/')[1],
                  slot: selected.slot,
                  side: letter(side),
                })
              : t('rackCodes.slotHere', {
                  bay: selected.bay,
                  level: selected.position.split('/')[1],
                  slot: selected.slot,
                })
          }}
          <input v-model="draft" name="code-value" spellcheck="false" maxlength="64" />
        </label>
        <span class="row">
          <button type="submit" name="code-set" :disabled="!draft.trim()">
            {{ t('rackCodes.set') }}
          </button>
          <button type="button" name="code-none" @click="setCode('')">
            {{ t('rackCodes.none') }}
          </button>
          <button
            type="button"
            name="code-reset"
            :disabled="!positions.has(selected.position)"
            @click="setCode(null)"
          >
            {{ t('rackCodes.reset') }}
          </button>
        </span>
      </form>
    </template>
  </div>
</template>

<style scoped>
.grid {
  overflow-x: auto;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

table {
  border-collapse: collapse;
  font-family: ui-monospace, monospace;
  font-size: 11px;
}

th {
  position: sticky;
  left: 0;
  padding: 2px 4px;
  background: var(--fm-surface);
  color: var(--fm-muted);
  font-weight: normal;
}

td {
  padding: 2px 4px;
  border: 1px solid var(--fm-border);
  white-space: nowrap;
  cursor: pointer;
}

td.set {
  font-weight: 700;
}

td.none {
  color: var(--fm-muted);
}

td.twice {
  color: var(--fm-error);
}

td.selected {
  outline: 2px solid var(--fm-accent);
  outline-offset: -2px;
}

.sides,
.row {
  display: flex;
  gap: 4px;
  margin-bottom: 6px;
}

.sides button[aria-pressed='true'] {
  font-weight: 700;
}

.edit {
  margin-top: 6px;
}

.edit label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: 4px;
}

.muted {
  color: var(--fm-muted);
}

.error {
  color: var(--fm-error);
}
</style>
