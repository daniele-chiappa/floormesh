/**
 * A conversation with the agent, in the map editor (ADR-0071) or in a live view (ADR-0072),
 * without the UI: the WebSocket `/api/maps/{slug}/agent` or `/api/views/{slug}/agent`
 * (contracts/agent-protocol.md), what the conversation said so far, and what the agent does
 * as it does it.
 *
 * The turn belongs to the server: when the connection drops, the chat opens the same
 * conversation again and finds the turn as it went on.
 *
 * What a proposal does and what came of it are written in the person's language from their
 * phrases (ADR-0074), the server's English kept for those it does not have.
 */

import type { Phrase } from '@floormesh/contracts'
import { i18n } from '@/i18n'
import { shelveLabel } from '@/lib/alarms'
import { formatDate, formatDateTime, formatTime } from '@/lib/format'

import type {
  AgentConversation,
  AgentErrorCode,
  AgentLimits,
  AgentProposal,
  AgentToEditor,
  AgentToolRecord,
  AgentToView,
  AttachmentLike,
  ConversationStatus,
  EditorContext,
  ShownOnMap,
  TurnStatus,
  ViewContext,
} from './agent-types'

export interface ChatTurn {
  turn: number
  said: string
  reply: string
  tools: AgentToolRecord[]
  /** `null` while it runs. */
  status: TurnStatus | null
  cost_usd: number | null
  /** Why it ended so, when not `done`. */
  message: string | null
  undone: boolean
  /** What it showed last on the map, in a live view. */
  shown: ShownOnMap | null
  /** What it proposed in a live view, each as it is now (ADR-0073). */
  proposals: AgentProposal[]
  at: string
}

/** A proposal that came to wait for the person's answer; `n` counts them. */
export interface ChatProposed {
  n: number
  turn: number
  proposal: AgentProposal
}

/** What the agent showed last, in a live view; `n` counts the shows. */
export interface ChatShow {
  n: number
  turn: number
  shown: ShownOnMap
}

export interface ChatState {
  connection: 'closed' | 'connecting' | 'open'
  id: string | null
  status: ConversationStatus | null
  turns: ChatTurn[]
  cost_usd: number
  limits: AgentLimits | null
  /** The turn Undo would take back, if any. */
  undoable: number | null
  /** What could not be done, said for the person. */
  error: { code: AgentErrorCode | 'closed'; message: string } | null
  /** What the agent showed last on the person's map, in a live view. */
  show: ChatShow | null
  /** The last proposal that came to wait, in a live view. */
  proposed: ChatProposed | null
}

/** What a conversation is on: a map, in its editor, or a live view. */
export type AgentOn = 'map' | 'view'

/** Errors after which the connection is not opened again by itself. */
const FINAL: ReadonlySet<number> = new Set([4400, 4401, 4403, 4404, 4429, 4503])
const MAX_DELAY = 30_000

export function agentUrl(
  slug: string,
  location: Pick<Location, 'protocol' | 'host'> = window.location,
  on: AgentOn = 'map',
): string {
  const scheme = location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${scheme}//${location.host}/api/${on}s/${encodeURIComponent(slug)}/agent`
}

export function emptyChat(): ChatState {
  return {
    connection: 'closed',
    id: null,
    status: null,
    turns: [],
    cost_usd: 0,
    limits: null,
    undoable: null,
    error: null,
    show: null,
    proposed: null,
  }
}

export class AgentChat {
  readonly state: ChatState = emptyChat()
  private socket: WebSocket | null = null
  private wanted: string | null | undefined = undefined
  private stopped = true
  private attempt = 0
  private timer: ReturnType<typeof setTimeout> | null = null

  constructor(
    private readonly slug: string,
    /** Called after each change of `state`. */
    private readonly changed: (state: ChatState) => void = () => {},
    private readonly createSocket: (url: string) => WebSocket = (u) => new WebSocket(u),
    private readonly url: string = agentUrl(slug),
  ) {}

  /** Open one of the person's conversations on the map, or a new one (`null`). */
  open(conversation: string | null): void {
    this.wanted = conversation
    this.stopped = false
    this.state.error = null
    if (this.socket?.readyState === 1) this.send({ type: 'open', v: 1, conversation })
    else if (!this.socket) this.connect()
    this.emit()
  }

  /**
   * Say something: a turn starts. The editor saves its changes first; a live view sends
   * no attachments (`null`).
   */
  say(
    text: string,
    context: EditorContext | ViewContext | null = null,
    attachments: AttachmentLike[] | null = [],
  ): void {
    this.state.error = null
    this.send({ type: 'say', v: 1, text, context, ...(attachments ? { attachments } : {}) })
  }

  stop(): void {
    this.send({ type: 'stop', v: 1 })
  }

  /** The person's answer to a proposal: yes carries it out, no leaves things as they are. */
  decide(proposal: string, yes: boolean): void {
    this.state.error = null
    this.send({ type: 'decide', v: 1, proposal, yes })
  }

  undo(): void {
    this.state.error = null
    this.send({ type: 'undo', v: 1 })
  }

  /** Whether a turn is under way. */
  get working(): boolean {
    return this.state.status === 'working'
  }

  /** Leave the conversation shown for a new one, opened by the next `open(null)`. */
  startNew(): void {
    this.close()
    this.wanted = undefined
    Object.assign(this.state, emptyChat())
    this.emit()
  }

  close(): void {
    this.stopped = true
    if (this.timer) clearTimeout(this.timer)
    this.socket?.close(1000, 'bye')
    this.socket = null
    this.state.connection = 'closed'
    this.emit()
  }

  private send(message: Record<string, unknown>): void {
    if (this.socket?.readyState !== 1) {
      this.state.error = { code: 'closed', message: i18n.global.t('agentChat.notConnected') }
      this.emit()
      return
    }
    this.socket.send(JSON.stringify(message))
  }

  private connect(): void {
    const socket = this.createSocket(this.url)
    this.socket = socket
    this.state.connection = 'connecting'
    socket.onopen = () => {
      this.state.connection = 'open'
      socket.send(
        JSON.stringify({ type: 'open', v: 1, conversation: this.wanted ?? this.state.id }),
      )
      this.emit()
    }
    socket.onmessage = (event: MessageEvent<string>) => {
      this.receive(JSON.parse(event.data) as AgentToEditor | AgentToView)
      this.emit()
    }
    socket.onclose = (event: CloseEvent) => {
      if (this.socket !== socket) return
      this.socket = null
      this.state.connection = 'closed'
      const retry = !this.stopped && !FINAL.has(event.code)
      if (retry) {
        // The same conversation, its turn as it went on meanwhile.
        this.wanted = this.state.id ?? this.wanted
        const delay = Math.min(MAX_DELAY, 1000 * 2 ** this.attempt++)
        this.timer = setTimeout(() => this.connect(), delay)
      }
      this.emit()
    }
  }

  private turn(number: number): ChatTurn | undefined {
    return this.state.turns.find((t) => t.turn === number)
  }

  private receive(message: AgentToEditor | AgentToView): void {
    const state = this.state
    switch (message.type) {
      case 'conversation':
        this.attempt = 0
        this.wanted = message.id
        Object.assign(state, conversationState(message))
        break
      case 'turn_started':
        state.status = 'working'
        state.undoable = null
        if (!this.turn(message.turn))
          state.turns.push({
            turn: message.turn,
            said: message.said,
            reply: '',
            tools: [],
            status: null,
            cost_usd: null,
            message: null,
            undone: false,
            shown: null,
            proposals: [],
            at: message.at,
          })
        break
      case 'text': {
        const turn = this.turn(message.turn)
        if (turn) turn.reply += message.delta
        break
      }
      case 'tool': {
        const turn = this.turn(message.turn)
        if (turn && !turn.tools.some((t) => t.call === message.call))
          turn.tools.push({
            call: message.call,
            name: message.name,
            summary: message.summary,
            ok: null,
            result: null,
          })
        break
      }
      case 'tool_result': {
        const tool = this.turn(message.turn)?.tools.find((t) => t.call === message.call)
        if (tool) Object.assign(tool, { ok: message.ok, result: message.summary })
        break
      }
      case 'turn_ended': {
        const turn = this.turn(message.turn)
        if (turn) {
          turn.status = message.status
          turn.cost_usd = message.cost_usd
          turn.message = message.message
          for (const tool of turn.tools)
            if (tool.ok === null)
              Object.assign(tool, { ok: false, result: i18n.global.t('agentChat.notFinished') })
        }
        state.cost_usd += message.cost_usd ?? 0
        if (state.status === 'working') state.status = 'idle'
        state.undoable = message.undoable ? message.turn : null
        break
      }
      case 'undone': {
        const turn = this.turn(message.turn)
        if (turn) turn.undone = true
        state.undoable = null
        break
      }
      case 'show': {
        const turn = this.turn(message.turn)
        if (turn) turn.shown = message.shown
        state.show = { n: (state.show?.n ?? 0) + 1, turn: message.turn, shown: message.shown }
        break
      }
      case 'proposal': {
        const turn = this.turn(message.turn)
        if (!turn) break
        const at = turn.proposals.findIndex((p) => p.id === message.proposal.id)
        if (at >= 0) turn.proposals[at] = message.proposal
        else {
          turn.proposals.push(message.proposal)
          if (message.proposal.status === 'waiting')
            state.proposed = {
              n: (state.proposed?.n ?? 0) + 1,
              turn: message.turn,
              proposal: message.proposal,
            }
        }
        break
      }
      case 'error':
        state.error = { code: message.code, message: message.message }
        if (message.code === 'busy' && state.status !== 'working') state.status = 'idle'
        break
    }
  }

  private emit(): void {
    this.changed(this.state)
  }
}

function conversationState(message: AgentConversation): Partial<ChatState> {
  return {
    id: message.id,
    status: message.status,
    turns: message.turns.map((t) => ({
      ...t,
      tools: t.tools.map((tool) => ({ ...tool })),
      message: null,
      shown: t.shown ?? null,
      proposals: [...(t.proposals ?? [])],
    })),
    cost_usd: message.cost_usd,
    limits: message.limits,
    undoable: message.undoable,
    error: null,
  }
}

// --- proposals in the person's language (ADR-0074) --------------------------------------------

type Params = Phrase['params']
type Values = Record<string, string>

const said = (value: Params[string]): string => (value === undefined ? '' : String(value))

/** A time a proposal names (ISO 8601, in UTC), as the person's language writes it. */
export function proposalTime(at: string): string {
  return formatDateTime(at, { dateStyle: 'short', timeStyle: 'short' })
}

/** A part of a sentence that only some proposals have: nothing when they do not. */
function part(name: 'note' | 'values' | 'confirm', value: Params[string]): string {
  if (value === undefined || value === '') return ''
  return i18n.global.t(`agentChat.parts.${name}`, { [name]: said(value) })
}

function alarm(p: Params): Values {
  return { title: said(p.title), subject: said(p.subject), note: part('note', p.note) }
}

function assignment(p: Params): Values {
  return {
    person: said(p.person),
    target: said(p.target),
    shift: said(p.shift),
    // A day (`YYYY-MM-DD`), the same wherever the page is.
    date: p.date === undefined ? '' : formatDate(said(p.date), { timeZone: 'UTC' }),
    start: p.start_at === undefined ? '' : proposalTime(said(p.start_at)),
    end: p.end_at === undefined ? '' : proposalTime(said(p.end_at)),
  }
}

const nothing = (): Values => ({})

/** The values each phrase of a proposal names, as the person's language writes them. */
const PROPOSALS = {
  'alarm.acknowledge': alarm,
  'alarm.silence': alarm,
  'alarm.shelve': (p: Params): Values => ({
    ...alarm(p),
    duration: shelveLabel(Number(p.minutes ?? 0)),
  }),
  'alarm.unshelve': alarm,
  'entity.action': (p: Params): Values => ({
    action: said(p.action),
    entity: said(p.entity),
    values: part('values', p.values),
    confirm: part('confirm', p.confirm),
  }),
  'stop.reason': (p: Params): Values => ({
    entity: said(p.entity),
    when: proposalTime(said(p.began_at)),
    reason: said(p.reason),
  }),
  'assign.shift': assignment,
  'assign.span': assignment,
  'assign.open': assignment,
  'unassign.shift': assignment,
  'unassign.span': assignment,
  'unassign.open': assignment,
} satisfies Record<string, (p: Params) => Values>

/** The values each phrase of a done proposal's outcome names. */
const OUTCOMES = {
  'done.acknowledged': nothing,
  'done.acknowledgedClosed': nothing,
  'done.silenced': nothing,
  'done.shelved': (p: Params): Values => ({
    time: formatTime(said(p.until_at), { hour: '2-digit', minute: '2-digit' }),
  }),
  'done.shelvedNow': nothing,
  'done.unshelved': nothing,
  'done.done': nothing,
  'done.accepted': nothing,
  'done.reasonGiven': (p: Params): Values => ({ reason: said(p.reason) }),
  'done.assigned': nothing,
  'done.unassigned': nothing,
} satisfies Record<string, (p: Params) => Values>

function known<K extends string>(table: Record<K, unknown>, key: string): key is K {
  return Object.prototype.hasOwnProperty.call(table, key)
}

/**
 * What a proposal does, in the person's language: from its phrase, or its English `text`
 * when it has none (made before phrases) or one this page does not know.
 */
export function proposalText(proposal: AgentProposal): string {
  const phrase = proposal.phrase
  if (!phrase || !known(PROPOSALS, phrase.key)) return proposal.text
  const values = PROPOSALS[phrase.key](phrase.params ?? {})
  return i18n.global.t(`agentChat.proposal.${phrase.key}`, values)
}

/**
 * What came of a proposal, in the person's language: from its phrase once done; a refusal's
 * `outcome` (the service's words) as it is.
 */
export function proposalOutcome(proposal: AgentProposal): string | null {
  const phrase = proposal.outcome_phrase
  if (!phrase || !known(OUTCOMES, phrase.key)) return proposal.outcome
  const values = OUTCOMES[phrase.key](phrase.params ?? {})
  return i18n.global.t(`agentChat.outcome.${phrase.key}`, values)
}
