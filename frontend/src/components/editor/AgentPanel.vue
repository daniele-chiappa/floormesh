<script setup lang="ts">
/**
 * The Agent panel (ADR-0071, ADR-0072): a chat with an agent that runs Claude Code, through
 * the Claude Agent SDK, with FloorMesh's MCP server as its only tool. In the map editor it
 * changes the map's draft as the person asks, each change shown on the map as it is made;
 * in a live view (`on: 'view'`) it reads the view and shows on the map what it speaks of,
 * and proposes what the person asks it to do, carried out once they say yes (ADR-0073).
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, triggerRef } from 'vue'
import { useI18n } from 'vue-i18n'

import { fetchAgentStatus, fetchViewAgentStatus } from '@/api/agent'
import {
  AgentChat,
  agentUrl,
  emptyChat,
  proposalOutcome,
  proposalText,
  type ChatState,
  type ChatTurn,
} from '@/lib/agent-chat'
import type {
  AgentProposal,
  AgentStatus,
  AttachmentLike,
  EditorContext,
  ShownOnMap,
  TurnStatus,
  ViewContext,
} from '@/lib/agent-types'
import HelpLink from '@/components/HelpLink.vue'
import { renderMarkdown } from '@/lib/markdown'
import type { WsDraftAgent } from '@floormesh/contracts'
import { formatDate, formatNumber, formatTime } from '@/lib/format'

const { t } = useI18n()

const props = withDefaults(
  defineProps<{
    slug: string
    status: AgentStatus
    /** What the conversation is on: the map of an editor, or a live view. */
    on?: 'map' | 'view'
    /** Whose agent is at work on the draft, if any's. */
    agentAt?: WsDraftAgent | null
    /** Whether it is this person's. */
    mine?: boolean
    /** Save the editor's changes before a turn: whether there is nothing left unsaved. */
    saveFirst?: () => Promise<boolean>
    /** What the page shows when a message is sent: the floor, the selection, the view. */
    context?: () => EditorContext | ViewContext | null
    /** Upload a drawing to the draft for the agent: its path in the map's files. */
    upload?: (file: File) => Promise<string>
    /** The floor shown, which drawings are dropped on. */
    floor?: string
    /** A live view's replay: the instant it shows (the agent answers about now). */
    replayAt?: string | null
    /** It has its own Close button (not in a tab). */
    closable?: boolean
  }>(),
  {
    on: 'map',
    agentAt: null,
    mine: false,
    saveFirst: async () => true,
    context: undefined,
    upload: undefined,
    floor: undefined,
    replayAt: null,
    closable: true,
  },
)

const emit = defineEmits<{
  close: []
  /** Show on the map what the agent shows (a live view). */
  show: [shown: ShownOnMap]
  /** Stop showing it: a new message is sent. */
  clear: []
  /** A proposal came to wait for the person: the page brings this panel up. */
  proposed: []
}>()

const inView = computed(() => props.on === 'view')
/** The agent proposes actions here (a live view whose agent may). */
const acting = computed(() => inView.value && !!props.status.actions)

/** How a turn ended, when not as it should. */
function statusLabel(status: TurnStatus): string {
  return status === 'done' ? '' : t(`agentPanel.turnStatus.${status}`)
}

/** Dollars, as the person's language writes them: `$0.42`, `0,42 $`. */
function usd(value: number): string {
  return formatNumber(value, {
    style: 'currency',
    currency: 'USD',
    currencyDisplay: 'narrowSymbol',
  })
}

// The chat changes its state in place: the panel draws it again at each change.
const view = shallowRef<ChatState>(emptyChat())
let shows = 0
let proposals = 0
/** A proposal that came to wait, its card to bring into view. */
let reveal: string | null = null
const chat = new AgentChat(
  props.slug,
  (changed) => {
    view.value = changed
    triggerRef(view)
    if (changed.show && changed.show.n !== shows) {
      shows = changed.show.n
      emit('show', changed.show.shown)
    }
    if (changed.proposed && changed.proposed.n !== proposals) {
      proposals = changed.proposed.n
      reveal = changed.proposed.proposal.id
      emit('proposed')
      showProposal(changed.proposed.proposal)
    }
    void follow()
  },
  undefined,
  agentUrl(props.slug, window.location, props.on),
)
view.value = chat.state
const state = view
const input = ref<HTMLTextAreaElement>()

/** Put the cursor in the message (the view's Agent button). */
function focusMessage(): void {
  input.value?.focus()
}

defineExpose({ focusMessage })

const text = ref('')
const list = ref<HTMLOListElement>()
const conversations = ref(props.status.conversations)
const chosen = ref<string>('')
/** A first message waits for its new conversation to open. */
let pending: {
  said: string
  context: EditorContext | ViewContext | null
  attachments: AttachmentLike[] | null
} | null = null

/** Drawings that go with the next message: what the importers read. */
const ACCEPTED = ['.dxf', '.dwg', '.svg', '.geojson', '.json']
const MAX_FILES = 10
const files = ref<File[]>([])
const picker = ref<HTMLInputElement>()
const dragging = ref(false)
const sending = ref(false)

const working = computed(() => state.value.status === 'working')
const ended = computed(() => state.value.status === 'ended')
const elsewhere = computed(() => props.agentAt !== null && !props.mine && !working.value)
const limits = computed(() => state.value.limits ?? props.status.limits)
const spent = computed(() =>
  limits.value
    ? t('agentPanel.spent', {
        spent: usd(state.value.cost_usd),
        budget: usd(limits.value.max_budget_usd),
      })
    : '',
)
const canSend = computed(
  () =>
    text.value.trim().length > 0 &&
    !working.value &&
    !elsewhere.value &&
    !ended.value &&
    !sending.value,
)
const undoable = computed(() => {
  const last = state.value.turns[state.value.turns.length - 1]
  return !working.value && last !== undefined && state.value.undoable === last.turn
})

onMounted(async () => {
  // The person's conversations as they are now: another tab may have started one.
  try {
    const fetchStatus = inView.value ? fetchViewAgentStatus : fetchAgentStatus
    conversations.value = (await fetchStatus(props.slug)).conversations
  } catch {
    // Those the page had.
  }
  // The latest conversation goes on; none (or one that ended): a new one at the first message.
  const latest = conversations.value[0]
  if (latest && latest.status !== 'ended') {
    chosen.value = latest.id
    chat.open(latest.id)
  }
})

onBeforeUnmount(() => {
  chat.close()
  clearInterval(ticker)
})

// --- proposals (ADR-0073) --------------------------------------------------------------------

/** The time, for how long a proposal still waits. */
const now = ref(Date.now())
const ticker = setInterval(() => {
  if (state.value.turns.some((t) => t.proposals.some((p) => p.status === 'waiting')))
    now.value = Date.now()
}, 1000)
/** Proposals answered from this page, until the backend says how they end. */
const answered = ref<string[]>([])

function answer(proposal: AgentProposal, yes: boolean): void {
  if (state.value.connection === 'open') answered.value = [...answered.value, proposal.id]
  chat.decide(proposal.id, yes)
}

function left(proposal: AgentProposal): string {
  const seconds = Math.max(0, Math.ceil((Date.parse(proposal.until) - now.value) / 1000))
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

/** How a proposal ended, with what came of it when it was carried out or refused. */
function outcomeOf(proposal: AgentProposal): string {
  if (proposal.status === 'waiting') return ''
  const label = t(`agentPanel.proposalStatus.${proposal.status}`)
  const told = proposal.status === 'done' || proposal.status === 'refused'
  const outcome = proposalOutcome(proposal)
  const said = outcome && outcome.toLowerCase() !== label.toLowerCase()
  return told && said ? t('agentPanel.withOutcome', { status: label, outcome }) : label
}

/** Show on the map what a proposal acts on, with what it does. */
function showProposal(proposal: AgentProposal): void {
  if (!proposal.shown) return
  const note = t('agentPanel.note', { text: proposalText(proposal) }).slice(0, 300)
  emit('show', { ...proposal.shown, note })
}

function choose(): void {
  if (chosen.value) chat.open(chosen.value)
  else chat.startNew() // it opens with the first message
}

function failed(message: string): void {
  chat.state.error = { code: 'busy', message }
  triggerRef(view)
}

function accept(list: FileList | readonly File[] | null | undefined): void {
  if (inView.value) return // a live view sends no drawings
  const chosen = [...(list ?? [])]
  const drawings = chosen.filter((f) => ACCEPTED.some((ext) => f.name.toLowerCase().endsWith(ext)))
  files.value = [...files.value, ...drawings].slice(0, MAX_FILES)
  if (drawings.length < chosen.length) failed(t('agentPanel.onlyDrawings'))
  else if (files.value.length === MAX_FILES && chosen.length) chat.state.error = null
}

function dropped(event: DragEvent): void {
  dragging.value = false
  accept(event.dataTransfer?.files)
}

function picked(event: Event): void {
  const input = event.target as HTMLInputElement
  accept(input.files)
  input.value = ''
}

async function send(): Promise<void> {
  if (!canSend.value) return
  const said = text.value.trim()
  sending.value = true
  try {
    if (!(await props.saveFirst())) {
      failed(t('agentPanel.notSaved'))
      return
    }
    const attachments: AttachmentLike[] | null = inView.value ? null : []
    try {
      // One after the other: each upload is a revision of the draft, in order.
      for (const file of props.upload && attachments ? files.value : [])
        attachments!.push({ path: await props.upload!(file), floor: props.floor ?? null })
    } catch (error) {
      const why = error instanceof Error ? error.message : String(error)
      failed(t('agentPanel.notUploaded', { why }))
      return
    }
    files.value = []
    text.value = ''
    emit('clear') // what the agent showed stays until the next message
    const context = props.context?.() ?? null
    if (state.value.id === null) {
      pending = { said, context, attachments }
      chat.open(null)
      return
    }
    chat.say(said, context, attachments)
  } finally {
    sending.value = false
  }
}

async function follow(): Promise<void> {
  const current = state.value
  if (pending !== null && current.id !== null && current.status === 'idle') {
    const { said, context, attachments } = pending
    pending = null
    chosen.value = current.id
    if (!conversations.value.some((c) => c.id === current.id))
      conversations.value = [
        {
          id: current.id,
          status: 'idle',
          title: said.slice(0, 120),
          turns: 0,
          cost_usd: 0,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        },
        ...conversations.value.map((c) =>
          c.status === 'ended' ? c : { ...c, status: 'ended' as const },
        ),
      ]
    chat.say(said, context, attachments)
  }
  // Kept at the bottom while the person reads there; a proposal's card always in view.
  const element = list.value
  if (!element) return
  const near = element.scrollHeight - element.scrollTop - element.clientHeight < 80
  const card = reveal
  reveal = null
  await nextTick()
  if (near) element.scrollTop = element.scrollHeight
  // Its id is a UUID: nothing to escape. (jsdom has no scrollIntoView.)
  if (card)
    element.querySelector(`.proposal[data-id="${card}"]`)?.scrollIntoView?.({ block: 'nearest' })
}

// Shown again (its tab brought up), the list starts from the latest turn.
let hidden = true
const resized =
  typeof ResizeObserver === 'undefined'
    ? null
    : new ResizeObserver(() => {
        const element = list.value
        if (!element) return
        const now = element.clientHeight === 0
        if (hidden && !now) element.scrollTop = element.scrollHeight
        hidden = now
      })
onMounted(() => {
  if (list.value) resized?.observe(list.value)
})
onBeforeUnmount(() => resized?.disconnect())

function onKey(event: KeyboardEvent): void {
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
    event.preventDefault()
    void send()
  }
}

function when(at: string): string {
  return formatTime(at, { hour: '2-digit', minute: '2-digit' })
}

function cost(turn: ChatTurn): string {
  return turn.cost_usd === null ? '' : usd(turn.cost_usd)
}

function mark(ok: boolean | null): string {
  return ok === null ? '…' : ok ? '✓' : '✗'
}

function titleOf(c: AgentStatus['conversations'][number]): string {
  const named = { title: c.title || t('agentPanel.untitled'), day: formatDate(c.updated_at) }
  const key = c.status === 'ended' ? 'agentPanel.conversationEnded' : 'agentPanel.conversationOf'
  return t(key, named)
}
</script>

<template>
  <aside
    class="agent-panel"
    :aria-label="t('agentPanel.title')"
    :data-on="on"
    :data-working="working ? 'true' : undefined"
    :data-dragging="dragging ? 'true' : undefined"
    @dragover.prevent="dragging = !inView"
    @dragleave="dragging = false"
    @drop.prevent="dropped"
  >
    <header>
      <h2>{{ t('agentPanel.title') }}</h2>
      <HelpLink
        v-if="inView"
        guide="agent"
        section="asking-about-a-live-view"
        :topic="t('agentPanel.title')"
      />
      <HelpLink v-else guide="agent" section="asking-for-the-map" :topic="t('agentPanel.title')" />
      <select
        v-model="chosen"
        name="agent-conversation"
        :aria-label="t('agentPanel.conversation')"
        @change="choose"
      >
        <option value="">{{ t('agentPanel.newConversation') }}</option>
        <option v-for="c in conversations" :key="c.id" :value="c.id">{{ titleOf(c) }}</option>
      </select>
      <button
        v-if="closable"
        type="button"
        class="close"
        name="close-agent"
        :aria-label="t('agentPanel.close')"
        @click="emit('close')"
      >
        ×
      </button>
    </header>

    <div
      v-if="limits"
      class="budget"
      :title="t('agentPanel.limits', { model: limits.model, n: formatNumber(limits.max_turns) })"
    >
      <meter :value="state.cost_usd" min="0" :max="limits.max_budget_usd" />
      <span>{{ spent }}</span>
    </div>

    <ol ref="list" class="turns">
      <li v-if="!state.turns.length && acting" class="empty">{{ t('agentPanel.empty.acting') }}</li>
      <li v-else-if="!state.turns.length && inView" class="empty">
        {{ t('agentPanel.empty.view') }}
      </li>
      <li v-else-if="!state.turns.length" class="empty">{{ t('agentPanel.empty.map') }}</li>
      <li
        v-for="turn in state.turns"
        :key="turn.turn"
        class="turn"
        :data-turn="turn.turn"
        :data-status="turn.status ?? 'working'"
        :data-undone="turn.undone ? 'true' : undefined"
      >
        <p class="said">{{ turn.said }}</p>
        <!-- eslint-disable-next-line vue/no-v-html -- sanitised by renderMarkdown -->
        <div v-if="turn.reply" class="reply" v-html="renderMarkdown(turn.reply)" />
        <section
          v-for="proposal in turn.proposals"
          :key="proposal.id"
          class="proposal"
          :data-id="proposal.id"
          :data-status="proposal.status"
          :aria-label="t('agentPanel.proposals')"
        >
          <p class="kicker">{{ t('agentPanel.proposed') }}</p>
          <p class="proposed">{{ proposalText(proposal) }}</p>
          <p v-if="proposal.why" class="agent-why">
            {{ t('agentPanel.why', { why: proposal.why }) }}
          </p>
          <div v-if="proposal.status === 'waiting'" class="decide">
            <button
              type="button"
              name="agent-do-it"
              class="primary"
              :disabled="answered.includes(proposal.id)"
              @click="answer(proposal, true)"
            >
              {{ t('agentPanel.doIt') }}
            </button>
            <button
              type="button"
              name="agent-no"
              :disabled="answered.includes(proposal.id)"
              @click="answer(proposal, false)"
            >
              {{ t('agentPanel.no') }}
            </button>
            <span class="left">{{ t('agentPanel.waits', { left: left(proposal) }) }}</span>
            <button
              v-if="proposal.shown"
              type="button"
              name="agent-proposal-show"
              class="link"
              @click="showProposal(proposal)"
            >
              {{ t('agentPanel.show') }}
            </button>
          </div>
          <p v-else class="outcome" role="status">{{ outcomeOf(proposal) }}</p>
        </section>
        <details v-if="turn.tools.length" class="tools" :open="turn.status === null">
          <summary>
            {{
              t('agentPanel.toolCalls', { n: formatNumber(turn.tools.length) }, turn.tools.length)
            }}
          </summary>
          <ul>
            <li v-for="tool in turn.tools" :key="tool.call" :data-ok="String(tool.ok)">
              <span class="mark" aria-hidden="true">{{ mark(tool.ok) }}</span>
              <code>{{ tool.name }}</code>
              <span v-if="tool.summary" class="summary">{{ tool.summary }}</span>
              <span v-if="tool.result" class="result">{{
                t('agentPanel.result', { result: tool.result })
              }}</span>
            </li>
          </ul>
        </details>
        <p class="meta">
          <span>{{ when(turn.at) }}</span>
          <span v-if="cost(turn)">{{ cost(turn) }}</span>
          <span v-if="turn.status === null" class="at-work">{{ t('agentPanel.working') }}</span>
          <span v-else-if="statusLabel(turn.status)" class="status">{{
            statusLabel(turn.status)
          }}</span>
          <span v-if="turn.undone" class="undone">{{ t('agentPanel.undone') }}</span>
          <button
            v-if="inView && turn.shown"
            type="button"
            name="agent-show-again"
            class="link"
            @click="emit('show', turn.shown)"
          >
            {{ t('agentPanel.showAgain') }}
          </button>
        </p>
        <p v-if="turn.message" class="why">{{ turn.message }}</p>
      </li>
    </ol>

    <p v-if="inView && replayAt" class="note replay" role="status">
      {{ t('agentPanel.replay') }}
    </p>
    <p v-if="state.error" class="error" role="alert">{{ state.error.message }}</p>
    <p v-else-if="elsewhere" class="note" role="status">
      {{ t('agentPanel.elsewhere', { who: agentAt?.by ?? '' }) }}
    </p>
    <p v-else-if="ended" class="note">{{ t('agentPanel.ended') }}</p>

    <form @submit.prevent="send">
      <ul v-if="files.length" class="attached" :aria-label="t('agentPanel.attached')">
        <li v-for="(file, i) in files" :key="`${i}:${file.name}`">
          <span>{{ file.name }}</span>
          <button
            type="button"
            :aria-label="t('agentPanel.leaveOut', { name: file.name })"
            @click="files = files.filter((_, at) => at !== i)"
          >
            ×
          </button>
        </li>
      </ul>
      <textarea
        ref="input"
        v-model="text"
        name="agent-message"
        rows="3"
        :aria-label="t('agentPanel.message')"
        :placeholder="inView ? t('agentPanel.askView') : t('agentPanel.askMap')"
        :disabled="working || elsewhere || ended"
        @keydown="onKey"
      />
      <div class="actions">
        <button v-if="working" type="button" name="agent-stop" class="danger" @click="chat.stop()">
          {{ t('agentPanel.stop') }}
        </button>
        <button v-else type="submit" name="agent-send" class="primary" :disabled="!canSend">
          {{ t('agentPanel.send') }}
        </button>
        <button
          v-if="!inView"
          type="button"
          name="agent-attach"
          :title="t('agentPanel.attachAbout')"
          :disabled="working || elsewhere || ended || files.length >= MAX_FILES"
          @click="picker?.click()"
        >
          {{ t('agentPanel.attach') }}
        </button>
        <input
          v-if="!inView"
          ref="picker"
          type="file"
          name="agent-files"
          multiple
          hidden
          :accept="ACCEPTED.join(',')"
          @change="picked"
        />
        <button
          v-if="!inView"
          type="button"
          name="agent-undo"
          :disabled="!undoable"
          @click="chat.undo()"
        >
          {{ t('agentPanel.undo') }}
        </button>
      </div>
    </form>
    <p class="fine">{{ t('agentPanel.fine') }}</p>
  </aside>
</template>

<style scoped>
.agent-panel {
  display: flex;
  flex-direction: column;
  min-height: 0;
  border-left: 1px solid var(--fm-border);
  background: var(--fm-surface);
}

header {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--fm-border);
}

h2 {
  margin: 0;
  font-size: 1rem;
}

header select {
  flex: 1;
  min-width: 0;
}

.close {
  padding: 0 8px;
}

.budget {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  font-size: 0.8rem;
  color: var(--fm-muted);
}

.budget meter {
  flex: 1;
}

.turns {
  flex: 1;
  margin: 0;
  padding: 8px 10px;
  overflow-y: auto;
  list-style: none;
}

.empty {
  color: var(--fm-muted);
  font-size: 0.85rem;
}

.turn {
  margin-bottom: 14px;
}

.turn[data-undone='true'] .reply {
  opacity: 0.55;
}

.said {
  margin: 0 0 6px auto;
  max-width: 90%;
  width: fit-content;
  padding: 6px 10px;
  border-radius: 10px;
  background: var(--fm-accent);
  color: var(--fm-on-accent);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.reply {
  font-size: 0.9rem;
  overflow-wrap: anywhere;
}

.reply :deep(p) {
  margin: 0 0 6px;
}

.reply :deep(pre) {
  overflow-x: auto;
  padding: 6px;
  background: var(--fm-bg);
}

.reply :deep(table) {
  border-collapse: collapse;
  font-size: 0.8rem;
}

.reply :deep(th),
.reply :deep(td) {
  padding: 2px 6px;
  border: 1px solid var(--fm-border);
}

.tools {
  margin: 4px 0;
  font-size: 0.8rem;
}

.proposal {
  margin: 6px 0;
  padding: 6px 8px;
  border: 1px solid var(--fm-accent);
  border-radius: 4px;
  background: var(--fm-bg);
  font-size: 0.85rem;
}

.proposal:not([data-status='waiting']) {
  border-color: var(--fm-border);
}

.proposal p {
  margin: 0 0 4px;
}

.proposal .kicker {
  font-size: 0.7rem;
  font-weight: 600;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--fm-muted);
}

.proposal .proposed {
  font-weight: 600;
  overflow-wrap: anywhere;
}

.proposal .agent-why {
  font-style: italic;
  color: var(--fm-muted);
  overflow-wrap: anywhere;
}

.proposal .decide {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.proposal .left {
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  color: var(--fm-muted);
}

.proposal .outcome {
  margin: 0;
  font-size: 0.8rem;
  color: var(--fm-muted);
}

.proposal[data-status='done'] .outcome {
  color: var(--fm-ok);
}

.proposal[data-status='refused'] .outcome {
  color: var(--fm-error);
}

.tools ul {
  margin: 4px 0 0;
  padding-left: 4px;
  list-style: none;
}

.tools li {
  margin-bottom: 2px;
}

.tools li[data-ok='false'] .mark {
  color: var(--fm-error);
}

.tools li[data-ok='true'] .mark {
  color: var(--fm-ok);
}

.summary,
.result {
  margin-left: 4px;
  color: var(--fm-muted);
}

.meta {
  display: flex;
  gap: 8px;
  margin: 4px 0 0;
  font-size: 0.75rem;
  color: var(--fm-muted);
}

.status,
.undone {
  font-weight: 600;
}

.why,
.error {
  margin: 4px 10px;
  font-size: 0.8rem;
  color: var(--fm-error);
}

.note {
  margin: 4px 10px;
  font-size: 0.8rem;
  color: var(--fm-muted);
}

form {
  padding: 8px 10px;
  border-top: 1px solid var(--fm-border);
}

textarea {
  box-sizing: border-box;
  width: 100%;
  resize: vertical;
}

.actions {
  display: flex;
  gap: 6px;
  margin-top: 6px;
}

.agent-panel[data-dragging='true'] {
  outline: 2px dashed var(--fm-accent);
  outline-offset: -4px;
}

.attached {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin: 0 0 6px;
  padding: 0;
  list-style: none;
  font-size: 0.8rem;
}

.attached li {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 1px 6px;
  border: 1px solid var(--fm-border);
  border-radius: 10px;
}

.attached button {
  padding: 0 4px;
}

.link {
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  font-size: inherit;
  cursor: pointer;
}

.agent-panel[data-on='view'] {
  border-left: 0;
}

.fine {
  margin: 0;
  padding: 0 10px 8px;
  font-size: 0.7rem;
  color: var(--fm-muted);
}
</style>
