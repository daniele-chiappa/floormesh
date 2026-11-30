<script setup lang="ts">
/**
 * A site's floors as a table (ADR-0062): their names, elevations, storey heights and slabs,
 * written back into the manifest. A floor that does not say its height is as high as the gap
 * to the floor above; the top one's walls then keep their own height. A slab is 0.25 m under
 * the floor's level when it does not say (iteration 19).
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

import { storeyHeight } from '@floormesh/engine/editor'

type Floor = Record<string, unknown>

const props = defineProps<{ floors: readonly Floor[] }>()
const emit = defineEmits<{ 'update:floors': [floors: Floor[]] }>()

const { t } = useI18n()

const rows = computed(() =>
  props.floors.map((floor) => {
    const id = String(floor.id ?? '')
    const own = typeof floor.height === 'number' && floor.height > 0 ? floor.height : null
    const slab = typeof floor.slab === 'number' && floor.slab >= 0 ? floor.slab : null
    const reached = storeyHeight(props.floors as Parameters<typeof storeyHeight>[0], id)
    const fallback =
      own !== null
        ? ''
        : reached !== null
          ? t('floorsEditor.toAbove', { height: Math.round(reached * 100) / 100 })
          : t('floorsEditor.ownWalls')
    return {
      id,
      name: String(floor.name ?? ''),
      elevation: Number(floor.elevation ?? 0),
      own,
      fallback,
      slab,
    }
  }),
)

/** One floor's field changed: a blank name, height or slab says nothing. */
function edit(index: number, key: 'name' | 'elevation' | 'height' | 'slab', raw: string): void {
  const next = props.floors.map((floor) => ({ ...floor }))
  const floor = next[index]
  if (!floor) return
  const text = raw.trim().replace(',', '.')
  if (key === 'name') {
    if (text) floor.name = raw.trim()
    else delete floor.name
  } else if (text === '') {
    if (key === 'elevation') floor.elevation = 0
    else delete floor[key]
  } else {
    const value = Number(text)
    if (
      !Number.isFinite(value) ||
      (key === 'height' && value <= 0) ||
      (key === 'slab' && value < 0)
    )
      return
    floor[key] = value
  }
  emit('update:floors', next)
}
</script>

<template>
  <table class="list-table floors-editor">
    <thead>
      <tr>
        <th>{{ t('floorsEditor.floor') }}</th>
        <th>{{ t('floorsEditor.name') }}</th>
        <th>{{ t('floorsEditor.elevation') }}</th>
        <th>{{ t('floorsEditor.height') }}</th>
        <th>{{ t('floorsEditor.slab') }}</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="(row, i) in rows" :key="row.id || i">
        <td>
          <code>{{ row.id }}</code>
        </td>
        <td>
          <input
            :name="`floor-${row.id}-name`"
            :aria-label="t('floorsEditor.nameOf', { floor: row.name || row.id })"
            :value="row.name"
            @change="edit(i, 'name', ($event.target as HTMLInputElement).value)"
          />
        </td>
        <td>
          <input
            :name="`floor-${row.id}-elevation`"
            :aria-label="t('floorsEditor.elevationOf', { floor: row.name || row.id })"
            inputmode="decimal"
            :value="row.elevation"
            @change="edit(i, 'elevation', ($event.target as HTMLInputElement).value)"
          />
        </td>
        <td>
          <input
            :name="`floor-${row.id}-height`"
            :aria-label="t('floorsEditor.heightOf', { floor: row.name || row.id })"
            inputmode="decimal"
            :value="row.own ?? ''"
            :placeholder="row.fallback"
            @change="edit(i, 'height', ($event.target as HTMLInputElement).value)"
          />
        </td>
        <td>
          <input
            :name="`floor-${row.id}-slab`"
            :aria-label="t('floorsEditor.slabOf', { floor: row.name || row.id })"
            inputmode="decimal"
            :value="row.slab ?? ''"
            placeholder="0.25"
            @change="edit(i, 'slab', ($event.target as HTMLInputElement).value)"
          />
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.floors-editor input {
  width: 100%;
  min-width: 0;
}
</style>
