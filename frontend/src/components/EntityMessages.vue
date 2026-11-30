<script setup lang="ts">
/**
 * An entity's journal of messages (iteration 11, DN4): what its device said, notes posted
 * through the API, integrations' answers to its actions. The newest first, read again
 * every ten seconds while the window is open; older ones on demand. In a replay, those
 * said until the instant replayed, read again as it moves. Nothing shows for an entity
 * that never had one.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { fetchMessages } from '@/api/entities'
import type { EntityMessage, MessageSeverity } from '@floormesh/contracts'
import { formatDateTime, formatTime } from '@/lib/format'

const props = defineProps<{
  view: string
  entityId: string
  /** The instant replayed (ms), when replaying: the messages until then. */
  until?: number | null
}>()

const { t } = useI18n()

const PAGE = 20
const EVERY_MS = 10_000
/** In a replay, read again at most this often as the instant moves. */
const REPLAY_MS = 1000

const messages = ref<EntityMessage[]>([])
const more = ref(false)
let timer: ReturnType<typeof setInterval> | undefined

async function load(): Promise<void> {
  const until = props.until
  try {
    if (until != null) {
      const journal = await fetchMessages(
        props.view,
        props.entityId,
        PAGE,
        new Date(until).toISOString(),
      )
      if (props.until !== until) return // the replay moved on meanwhile
      messages.value = journal.messages
      more.value = journal.more
      return
    }
    const journal = await fetchMessages(props.view, props.entityId, PAGE)
    const older = messages.value.slice(PAGE)
    messages.value = [...journal.messages, ...older]
    if (!older.length) more.value = journal.more
  } catch {
    // the window stays usable without its journal
  }
}

let replayed: ReturnType<typeof setTimeout> | undefined
watch(
  () => props.until,
  (until, before) => {
    if ((until == null) !== (before == null)) {
      messages.value = [] // into a replay, or back to live
      void load()
    } else if (until != null) {
      replayed ??= setTimeout(() => {
        replayed = undefined
        void load()
      }, REPLAY_MS)
    }
  },
)

async function loadOlder(): Promise<void> {
  const oldest = messages.value[messages.value.length - 1]
  if (!oldest) return
  const journal = await fetchMessages(props.view, props.entityId, PAGE, oldest.ts)
  messages.value = [...messages.value, ...journal.messages]
  more.value = journal.more
}

onMounted(() => {
  void load()
  timer = setInterval(() => {
    if (props.until == null) void load()
  }, EVERY_MS)
})
onBeforeUnmount(() => {
  clearInterval(timer)
  clearTimeout(replayed)
})
watch(
  () => props.entityId,
  () => {
    messages.value = []
    void load()
  },
)

const SEVERITIES: readonly MessageSeverity[] = ['info', 'warning', 'error', 'critical']
/** The severities' names, once per language. */
const severities = computed(
  () =>
    Object.fromEntries(SEVERITIES.map((s) => [s, t(`entityMessages.severities.${s}`)])) as Record<
      string,
      string
    >,
)

const when = (ts: string) => {
  const at = new Date(ts)
  const today = at.toDateString() === new Date().toDateString()
  return today ? formatTime(at) : formatDateTime(at)
}
</script>

<template>
  <details v-if="messages.length" class="entity-messages" open>
    <summary>{{ t('entityMessages.title') }}</summary>
    <ol>
      <li
        v-for="m in messages"
        :key="m.ts + m.text"
        :data-severity="m.severity"
        :title="`${m.source}${Object.keys(m.data).length ? ` · ${JSON.stringify(m.data)}` : ''}`"
      >
        <span class="when">{{ when(m.ts) }}</span>
        <span class="severity">{{ severities[m.severity] ?? m.severity }}</span>
        <span class="text"
          ><strong v-if="m.code">{{ m.code }}</strong> {{ m.text }}</span
        >
      </li>
    </ol>
    <button v-if="more" type="button" name="older" @click="loadOlder">
      {{ t('entityMessages.older') }}
    </button>
  </details>
</template>

<style scoped>
.entity-messages {
  margin-top: 8px;
  font-size: 12px;
}

summary {
  color: var(--fm-muted);
  cursor: pointer;
}

ol {
  max-height: 160px;
  margin: 4px 0 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}

li {
  display: grid;
  grid-template-columns: auto auto 1fr;
  gap: 6px;
  padding: 2px 0;
  border-bottom: 1px solid var(--fm-border);
}

.when {
  color: var(--fm-muted);
}

.severity {
  align-self: start;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--fm-surface);
  font-size: 10px;
  text-transform: uppercase;
}

[data-severity='warning'] .severity {
  background: #f0c36d;
}

[data-severity='error'] .severity,
[data-severity='critical'] .severity {
  background: var(--fm-error);
  color: var(--fm-on-error);
}

button {
  margin-top: 4px;
  font-size: 11px;
}
</style>
