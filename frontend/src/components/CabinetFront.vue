<script setup lang="ts">
/**
 * A cabinet's front (iteration 11, DN2): its units numbered from the top, the devices in
 * them at their height and size (`slot`, `units`), those that share a unit or do not fit
 * in red. People who may move things (`entities:move`) drag a device to another unit,
 * or send it to a unit of another cabinet of the view; the server checks it fits, and
 * the device's cables follow.
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { rackEntity } from '@/api/entities'
import { slotOf } from '@floormesh/engine'
import type { LiveEntity } from '@floormesh/contracts'

const props = defineProps<{
  cabinet: LiveEntity
  /** The devices inside it. */
  devices: LiveEntity[]
  /** The view's other cabinets: entities with units. */
  cabinets: LiveEntity[]
  /** The view where devices may be moved (`entities:move`), if any. */
  moveIn: string | null
}>()
const emit = defineEmits<{ done: [message: string]; failed: [message: string] }>()

const { t } = useI18n()

const count = computed(() => props.cabinet.widget.view3d.slots?.count ?? 0)
const units = computed(() => Array.from({ length: count.value }, (_, i) => count.value - i))

interface Placed {
  device: LiveEntity
  slot: number
  last: number
  wrong: boolean
}

/** The devices in units, those overlapping or beyond the last unit marked. */
const placed = computed<Placed[]>(() => {
  const uses = props.devices
    .map((device) => ({ device, use: slotOf(device) }))
    .filter((d): d is { device: LiveEntity; use: NonNullable<ReturnType<typeof slotOf>> } =>
      Boolean(d.use),
    )
  return uses.map(({ device, use }) => {
    const last = use.slot + use.units - 1
    const shares = uses.some(
      (other) =>
        other.device !== device &&
        other.use.slot <= last &&
        use.slot <= other.use.slot + other.use.units - 1,
    )
    return { device, slot: use.slot, last, wrong: shares || last > count.value }
  })
})
const loose = computed(() => props.devices.filter((d) => !slotOf(d)))

const busy = ref(false)
const dragged = ref<string | null>(null)
const target = ref<number | null>(null)
const moving = ref<string | null>(null)
const elsewhere = ref('')
const unit = ref(1)

const movable = (device: LiveEntity) =>
  Boolean(props.moveIn) && device.manual && !device.tags.includes('locked')

function rows(p: Placed): string {
  const top = count.value - Math.min(p.last, count.value) + 1
  const bottom = count.value - Math.max(p.slot, 1) + 2
  return `${Math.max(top, 1)} / ${Math.max(bottom, top + 1)}`
}

const span = (first: number, last: number) => (first === last ? `U${first}` : `U${first}–U${last}`)

async function rack(id: string, container: string, slot: number): Promise<void> {
  if (!props.moveIn) return
  busy.value = true
  try {
    await rackEntity(props.moveIn, id, { container, slot })
    emit('done', `${id}: ${container} U${slot}`)
    moving.value = null
  } catch (error) {
    emit('failed', `${id}: ${error instanceof Error ? error.message : String(error)}`)
  } finally {
    busy.value = false
  }
}

function drop(slot: number): void {
  const id = dragged.value
  dragged.value = null
  target.value = null
  if (id) void rack(id, props.cabinet.id, slot)
}

function startMoving(device: LiveEntity): void {
  moving.value = device.id
  elsewhere.value = props.cabinets.find((c) => c.id !== props.cabinet.id)?.id ?? props.cabinet.id
  unit.value = slotOf(device)?.slot ?? 1
}
</script>

<template>
  <div class="cabinet-front" :data-cabinet="cabinet.id">
    <div class="rack" :style="{ gridTemplateRows: `repeat(${count}, 13px)` }">
      <div
        v-for="(u, i) in units"
        :key="u"
        class="unit"
        :class="{ target: target === u }"
        :style="{ gridRow: `${i + 1}` }"
        :data-unit="u"
        @dragover.prevent="dragged && (target = u)"
        @dragleave="target === u && (target = null)"
        @drop.prevent="drop(u)"
      >
        <span>{{ u }}</span>
      </div>
      <div
        v-for="p in placed"
        :key="p.device.id"
        class="device"
        :class="{ wrong: p.wrong, movable: movable(p.device) }"
        :style="{ gridRow: rows(p) }"
        :data-device="p.device.id"
        :data-severity="p.device.widget.severity ?? ''"
        :draggable="movable(p.device) && !busy"
        :title="`${p.device.id} · ${span(p.slot, p.last)}`"
        @dragstart="dragged = p.device.id"
        @dragend="dragged = null"
      >
        <strong>{{ p.device.id }}</strong>
        <span>{{ span(p.slot, p.last) }}</span>
        <button
          v-if="movable(p.device)"
          type="button"
          :name="`move-${p.device.id}`"
          :title="t('cabinetFront.moveAbout')"
          @click="startMoving(p.device)"
        >
          ⇄
        </button>
      </div>
    </div>
    <p v-if="loose.length" class="loose">
      {{ t('cabinetFront.loose', { ids: loose.map((d) => d.id).join(', ') }) }}
    </p>
    <form v-if="moving" class="move" @submit.prevent="rack(moving, elsewhere, unit)">
      <i18n-t keypath="cabinetFront.moveTo" tag="span" class="what" scope="global">
        <template #device>
          <strong>{{ moving }}</strong>
        </template>
        <template #cabinet>
          <select v-model="elsewhere" name="cabinet" :aria-label="t('cabinetFront.cabinet')">
            <option v-for="c in cabinets" :key="c.id" :value="c.id">{{ c.id }}</option>
          </select>
        </template>
      </i18n-t>
      <label
        >{{ t('cabinetFront.unit') }}
        <input v-model.number="unit" name="unit" type="number" min="1"
      /></label>
      <button type="submit" name="rack" :disabled="busy">{{ t('cabinetFront.move') }}</button>
      <button type="button" @click="moving = null">{{ t('cabinetFront.cancel') }}</button>
    </form>
  </div>
</template>

<style scoped>
.cabinet-front {
  font-size: 12px;
}

.rack {
  display: grid;
  grid-template-columns: 26px 1fr;
  max-height: 360px;
  overflow-y: auto;
  border: 1px solid var(--fm-border);
  background: var(--fm-surface);
}

.unit {
  grid-column: 1 / 3;
  border-bottom: 1px dashed var(--fm-border);
  color: var(--fm-muted);
  font-size: 9px;
  line-height: 12px;
}

.unit span {
  display: inline-block;
  width: 22px;
  text-align: right;
}

.unit.target {
  background: color-mix(in srgb, var(--fm-accent) 25%, transparent);
}

.device {
  display: flex;
  grid-column: 2;
  gap: 6px;
  align-items: center;
  margin: 1px 2px;
  padding: 0 4px;
  overflow: hidden;
  border: 1px solid var(--fm-fg);
  border-radius: 2px;
  background: var(--fm-bg);
  line-height: 11px;
  pointer-events: auto;
}

.device.movable {
  cursor: grab;
}

.device.wrong {
  border-color: var(--fm-error);
  background: color-mix(in srgb, var(--fm-error) 18%, var(--fm-bg));
}

.device[data-severity='critical'] strong {
  color: var(--fm-error);
}

.device button {
  margin-left: auto;
  padding: 0 3px;
  border: 0;
  background: none;
  font-size: 11px;
}

.loose {
  margin: 4px 0 0;
  color: var(--fm-muted);
}

.move {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin-top: 6px;
}

.move input {
  width: 4em;
}

/* The device and the cabinet stay items of the form's row, as the words between them. */
.move .what {
  display: contents;
}
</style>
