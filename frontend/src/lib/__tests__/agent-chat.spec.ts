import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AgentProposal, Phrase } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { formatTime } from '@/lib/format'
import { AgentChat, agentUrl, proposalOutcome, proposalText, proposalTime } from '../agent-chat'
import { conversation, FakeSocket } from './agent-fixtures'

function chat(): { chat: AgentChat; changes: number[] } {
  const changes: number[] = []
  const made = new AgentChat(
    'hall',
    (state) => changes.push(state.turns.length),
    (url) => new FakeSocket(url) as unknown as WebSocket,
    'ws://test/api/maps/hall/agent',
  )
  return { chat: made, changes }
}

beforeEach(() => {
  FakeSocket.made = []
  vi.useFakeTimers()
})
afterEach(() => vi.useRealTimers())

describe('a conversation with the agent', () => {
  it('is reached on the map', () => {
    expect(agentUrl('demo plant', { protocol: 'https:', host: 'fm.example' })).toBe(
      'wss://fm.example/api/maps/demo%20plant/agent',
    )
  })

  it('opens, and tells a turn as it goes', () => {
    const { chat: c, changes } = chat()
    c.open(null)
    FakeSocket.last.opened()
    expect(FakeSocket.last.sent).toEqual([{ type: 'open', v: 1, conversation: null }])
    FakeSocket.last.receive(conversation())
    expect(c.state.id).toBe('c1')

    c.say('Trace the walls.')
    expect(FakeSocket.last.sent[1]).toMatchObject({ type: 'say', text: 'Trace the walls.' })
    const socket = FakeSocket.last
    socket.receive({
      type: 'turn_started',
      turn: 1,
      at: '2026-11-18T09:00:00Z',
      said: 'Trace the walls.',
    })
    expect(c.working).toBe(true)
    socket.receive({ type: 'text', turn: 1, delta: 'Tracing ' })
    socket.receive({
      type: 'tool',
      turn: 1,
      call: 't1',
      name: 'convert_drawing',
      summary: 'to wall',
    })
    socket.receive({ type: 'text', turn: 1, delta: 'done.' })
    socket.receive({ type: 'tool', turn: 1, call: 't2', name: 'check_draft', summary: '' })
    socket.receive({ type: 'tool_result', turn: 1, call: 't1', ok: true, summary: '42 added' })
    socket.receive({
      type: 'turn_ended', turn: 1, status: 'done', cost_usd: 0.3, message: null, undoable: true,
    }) // prettier-ignore
    const [turn] = c.state.turns
    expect(turn).toMatchObject({ said: 'Trace the walls.', reply: 'Tracing done.', status: 'done' })
    expect(turn!.tools).toEqual([
      { call: 't1', name: 'convert_drawing', summary: 'to wall', ok: true, result: '42 added' },
      { call: 't2', name: 'check_draft', summary: '', ok: false, result: 'not finished' },
    ])
    expect(c.working).toBe(false)
    expect(c.state.cost_usd).toBeCloseTo(0.3)
    expect(c.state.undoable).toBe(1)
    expect(changes.length).toBeGreaterThan(5)

    c.undo()
    expect(socket.sent[socket.sent.length - 1]).toEqual({ type: 'undo', v: 1 })
    socket.receive({ type: 'undone', turn: 1, etag: '3.9' })
    expect(c.state.turns[0]!.undone).toBe(true)
    expect(c.state.undoable).toBeNull()
  })

  it('says what could not be done', () => {
    const { chat: c } = chat()
    c.say('too soon')
    expect(c.state.error?.code).toBe('closed')
    c.open('c1')
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation())
    FakeSocket.last.receive({ type: 'error', code: 'limit', message: 'budget spent' })
    expect(c.state.error).toEqual({ code: 'limit', message: 'budget spent' })
  })

  it('opens the same conversation again when the connection drops, but not when refused', () => {
    const { chat: c } = chat()
    c.open(null)
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation({ id: 'c7' }))
    FakeSocket.last.close(1006)
    expect(c.state.connection).toBe('closed')
    vi.advanceTimersByTime(1000)
    expect(FakeSocket.made).toHaveLength(2)
    FakeSocket.last.opened()
    expect(FakeSocket.last.sent).toEqual([{ type: 'open', v: 1, conversation: 'c7' }])

    FakeSocket.last.receive({ type: 'error', code: 'forbidden', message: 'no more' })
    FakeSocket.last.close(4403)
    vi.advanceTimersByTime(60_000)
    expect(FakeSocket.made).toHaveLength(2)
  })

  it('starts a new conversation afresh', () => {
    const { chat: c } = chat()
    c.open('c1')
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation({ turns: [], cost_usd: 1.2 }))
    c.startNew()
    expect(c.state.cost_usd).toBe(0)
    expect(c.state.id).toBeNull()
    c.open(null)
    FakeSocket.last.opened()
    expect(FakeSocket.last.sent).toEqual([{ type: 'open', v: 1, conversation: null }])
  })

  it('is reached in a live view, says no attachments there, and tells what it shows', () => {
    expect(agentUrl('logistics', { protocol: 'http:', host: 'fm.local' }, 'view')).toBe(
      'ws://fm.local/api/views/logistics/agent',
    )
    const { chat: c } = chat()
    c.open(null)
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation({ map: null, view: 'logistics' }))
    c.say('Where is AGV 3?', { floor: 'P1', time_zone: 'Europe/Rome' }, null)
    expect(FakeSocket.last.latest).toEqual({
      type: 'say', v: 1, text: 'Where is AGV 3?', context: { floor: 'P1', time_zone: 'Europe/Rome' },
    }) // prettier-ignore
    FakeSocket.last.receive({
      type: 'turn_started',
      turn: 1,
      at: '2026-11-19T08:00:00Z',
      said: 'x',
    })
    const shown = { floor: 'P1', entities: ['agv-03'], places: [], locations: [], note: 'here' }
    FakeSocket.last.receive({ type: 'show', turn: 1, shown })
    FakeSocket.last.receive({ type: 'show', turn: 1, shown: { ...shown, entities: ['agv-04'] } })
    expect(c.state.show).toMatchObject({ n: 2, turn: 1, shown: { entities: ['agv-04'] } })
    expect(c.state.turns[0]!.shown).toMatchObject({ entities: ['agv-04'] })
    // Opened again: each turn keeps what it showed last.
    FakeSocket.last.receive(
      conversation({
        map: null,
        view: 'logistics',
        turns: [{ turn: 1, said: 'x', reply: '', tools: [], at: '2026-11-19T08:00:00Z', shown }],
      }),
    )
    expect(c.state.turns[0]!.shown).toEqual(shown)
  })

  it("tells what the agent proposes as it goes, and sends the person's answer", () => {
    const { chat: c } = chat()
    c.open(null)
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation({ map: null, view: 'logistics' }))
    FakeSocket.last.receive({
      type: 'turn_started',
      turn: 1,
      at: '2026-11-20T08:00:00Z',
      said: 'x',
    })
    const waiting = {
      id: 'p-1',
      action: { kind: 'entity_action', entity: 'cart-01', action: 'loaded', fields: {} },
      text: 'Loaded on cart-01',
      why: 'You asked.',
      shown: { floor: null, entities: ['cart-01'], places: [], locations: [], note: null },
      status: 'waiting',
      until: '2026-11-20T08:02:00Z',
      outcome: null,
      at: '2026-11-20T08:00:00Z',
    }
    FakeSocket.last.receive({ type: 'proposal', turn: 1, proposal: waiting })
    expect(c.state.turns[0]!.proposals).toEqual([waiting])
    expect(c.state.proposed).toMatchObject({ n: 1, turn: 1, proposal: { id: 'p-1' } })
    c.decide('p-1', true)
    expect(FakeSocket.last.latest).toEqual({ type: 'decide', v: 1, proposal: 'p-1', yes: true })
    const done = { ...waiting, status: 'done', outcome: 'done' }
    FakeSocket.last.receive({ type: 'proposal', turn: 1, proposal: done })
    expect(c.state.turns[0]!.proposals).toEqual([done]) // in its place
    expect(c.state.proposed?.n).toBe(1) // it came to wait once
    // Opened again: the turn keeps its proposals, each as it ended.
    FakeSocket.last.receive(
      conversation({
        map: null,
        view: 'logistics',
        turns: [
          {
            turn: 1,
            said: 'x',
            reply: '',
            tools: [],
            at: '2026-11-20T08:00:00Z',
            proposals: [done],
          },
        ],
      }),
    )
    expect(c.state.turns[0]!.proposals).toEqual([done])
  })
})

describe("a proposal, in the person's language", () => {
  afterEach(() => setLocale('en', false))

  const TEXT = 'The English the server wrote'
  const NOON = '2026-11-20T12:00:00Z'
  const LATER = '2026-11-20T16:30:00Z'

  function proposal(phrase: Phrase | null, fields: Partial<AgentProposal> = {}): AgentProposal {
    return {
      id: 'p-1',
      action: { kind: 'entity_action', entity: 'cart-01', action: 'note', fields: {} },
      text: TEXT,
      phrase,
      why: null,
      shown: null,
      status: 'waiting',
      until: '2026-11-20T08:02:00Z',
      outcome: null,
      outcome_phrase: null,
      at: '2026-11-20T08:00:00Z',
      ...fields,
    }
  }

  const say = (key: string, params: Phrase['params'] = {}) =>
    proposalText(proposal({ key, params }))
  const alarm = { title: 'Door forced', subject: 'door-3' }
  const ada = { person: 'Ada Rossi', target: 'bench-2' }
  const shift = { ...ada, shift: 'morning', date: '2026-11-21' }
  const span = { ...ada, start_at: NOON, end_at: LATER }
  const open = { ...ada, start_at: NOON }

  it('reads as the server writes it, in English', () => {
    expect(say('alarm.acknowledge', { ...alarm, note: 'on my way' })).toBe(
      'Acknowledge the alarm “Door forced” on door-3, with the note “on my way”',
    )
    expect(say('alarm.acknowledge', alarm)).toBe('Acknowledge the alarm “Door forced” on door-3')
    expect(say('alarm.silence', alarm)).toBe(
      'Silence the sirens of the alarm “Door forced” on door-3',
    )
    expect(say('alarm.shelve', { ...alarm, minutes: 30 })).toBe(
      'Shelve the alarm “Door forced” on door-3 for 30 minutes',
    )
    expect(say('alarm.shelve', { ...alarm, minutes: 60, note: 'fixing it' })).toBe(
      'Shelve the alarm “Door forced” on door-3 for 1 hour, with the note “fixing it”',
    )
    expect(say('alarm.unshelve', alarm)).toBe(
      'Take the alarm “Door forced” on door-3 back from the shelf',
    )
    const note = { action: 'Note', entity: 'cart-01', values: 'Note: checked by the agent' }
    expect(say('entity.action', note)).toBe('Note on cart-01 (Note: checked by the agent)')
    expect(say('entity.action', { ...note, confirm: 'Write it on the cart?' })).toBe(
      'Note on cart-01 (Note: checked by the agent). Write it on the cart?',
    )
    expect(say('entity.action', { action: 'Start', entity: 'Bench 2' })).toBe('Start on Bench 2')
    expect(say('stop.reason', { entity: 'press-2', began_at: NOON, reason: 'Jam' })).toBe(
      `Give the stop of press-2 that began at ${proposalTime(NOON)} the reason “Jam”`,
    )
    expect(say('assign.shift', shift)).toBe(
      'Assign Ada Rossi to bench-2 for the morning shift of 11/21/2026',
    )
    const [start, end] = [proposalTime(NOON), proposalTime(LATER)]
    expect(say('assign.span', span)).toBe(`Assign Ada Rossi to bench-2 from ${start} to ${end}`)
    expect(say('assign.open', open)).toBe(
      `Assign Ada Rossi to bench-2 from ${start}, until further notice`,
    )
    expect(say('unassign.shift', shift)).toBe(
      'End the assignment of Ada Rossi to bench-2 for the morning shift of 11/21/2026',
    )
    expect(say('unassign.span', span)).toBe(
      `End the assignment of Ada Rossi to bench-2 from ${start} to ${end}`,
    )
    expect(say('unassign.open', open)).toBe(
      `End the assignment of Ada Rossi to bench-2 from ${start}, until further notice`,
    )
    // A day and an hour, as English writes them, wherever the page is.
    expect(proposalTime(NOON)).toMatch(/^11\/20\/26, \d{1,2}:\d\d [AP]M$/)
  })

  it('is written in Italian, data as it is', () => {
    setLocale('it', false)
    expect(say('alarm.acknowledge', { ...alarm, note: 'arrivo' })).toBe(
      "Prendi in carico l'allarme «Door forced» su door-3, con la nota «arrivo»",
    )
    expect(say('alarm.silence', alarm)).toBe(
      "Silenzia le sirene dell'allarme «Door forced» su door-3",
    )
    expect(say('alarm.shelve', { ...alarm, minutes: 30 })).toBe(
      "Sospendi l'allarme «Door forced» su door-3 per 30 minuti",
    )
    expect(say('alarm.shelve', { ...alarm, minutes: 120 })).toBe(
      "Sospendi l'allarme «Door forced» su door-3 per 2 ore",
    )
    expect(say('alarm.unshelve', alarm)).toBe(
      "Togli la sospensione all'allarme «Door forced» su door-3",
    )
    expect(
      say('entity.action', {
        action: 'Note',
        entity: 'cart-01',
        values: 'Note: checked by the agent',
        confirm: 'Write it on the cart?',
      }),
    ).toBe('Note su cart-01 (Note: checked by the agent). Write it on the cart?')
    expect(say('stop.reason', { entity: 'press-2', began_at: NOON, reason: 'Inceppamento' })).toBe(
      `Indica la causa «Inceppamento» per il fermo di press-2 iniziato il ${proposalTime(NOON)}`,
    )
    expect(say('assign.shift', shift)).toBe(
      'Assegna Ada Rossi a bench-2 per il turno morning del 21/11/2026',
    )
    const [start, end] = [proposalTime(NOON), proposalTime(LATER)]
    expect(say('assign.span', span)).toBe(`Assegna Ada Rossi a bench-2 dal ${start} al ${end}`)
    expect(say('assign.open', open)).toBe(
      `Assegna Ada Rossi a bench-2 dal ${start}, fino a nuovo avviso`,
    )
    expect(say('unassign.shift', shift)).toBe(
      "Termina l'assegnazione di Ada Rossi a bench-2 per il turno morning del 21/11/2026",
    )
    expect(say('unassign.span', span)).toBe(
      `Termina l'assegnazione di Ada Rossi a bench-2 dal ${start} al ${end}`,
    )
    expect(say('unassign.open', open)).toBe(
      `Termina l'assegnazione di Ada Rossi a bench-2 dal ${start}, fino a nuovo avviso`,
    )
    expect(proposalTime(NOON)).toMatch(/^20\/11\/26, \d\d:\d\d$/)
  })

  it('keeps the English text without a phrase, or with one it does not know', () => {
    setLocale('it', false)
    expect(proposalText(proposal(null))).toBe(TEXT)
    // Recorded before phrases: the field is not there at all.
    const older: Partial<AgentProposal> = proposal(null)
    delete older.phrase
    expect(proposalText(older as AgentProposal)).toBe(TEXT)
    expect(say('alarm.escalate', alarm)).toBe(TEXT)
    expect(say('toString')).toBe(TEXT)
    expect(say('alarm')).toBe(TEXT)
  })

  it('says what came of it from its phrase, and a refusal as the service said it', () => {
    const done = (key: string, params: Phrase['params'] = {}, outcome = 'in English') =>
      proposalOutcome(proposal(null, { status: 'done', outcome, outcome_phrase: { key, params } }))
    const until = { until_at: LATER }
    const hhmm = () => formatTime(LATER, { hour: '2-digit', minute: '2-digit' })
    const cases: [string, Phrase['params'], string, string][] = [
      ['done.acknowledged', {}, 'acknowledged', 'preso in carico'],
      ['done.acknowledgedClosed', {}, 'acknowledged, and closed', 'preso in carico, e chiuso'],
      ['done.silenced', {}, 'its sirens silenced', 'sirene silenziate'],
      ['done.shelvedNow', {}, 'shelved', 'sospeso'],
      ['done.unshelved', {}, 'taken back from the shelf', 'sospensione tolta'],
      ['done.done', {}, 'done', 'fatto'],
      [
        'done.accepted',
        {},
        'accepted by the device, not done yet',
        'accettato dal dispositivo, non ancora eseguito',
      ],
      [
        'done.reasonGiven',
        { reason: 'Jam' },
        "the stop's reason is Jam",
        'la causa del fermo è Jam',
      ],
      ['done.assigned', {}, 'assigned', 'assegnato'],
      ['done.unassigned', {}, 'the assignment ended', "l'assegnazione è terminata"],
    ]
    for (const [key, params, english] of cases) expect(done(key, params)).toBe(english)
    expect(done('done.shelved', until)).toBe(`shelved until ${hhmm()}`)
    setLocale('it', false)
    for (const [key, params, , italian] of cases) expect(done(key, params)).toBe(italian)
    expect(done('done.shelved', until)).toBe(`sospeso fino alle ${hhmm()}`)

    expect(done('done.exploded', {}, 'blew up')).toBe('blew up')
    const refused = proposal(null, { status: 'refused', outcome: 'already acknowledged by ada' })
    expect(proposalOutcome(refused)).toBe('already acknowledged by ada')
    expect(proposalOutcome(proposal(null))).toBeNull()
  })

  it("tells the chat's own messages in Italian", () => {
    setLocale('it', false)
    const { chat: c } = chat()
    c.say('troppo presto')
    expect(c.state.error).toEqual({ code: 'closed', message: "Non connesso all'agente: riprova." })
    c.open(null)
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation())
    const socket = FakeSocket.last
    socket.receive({ type: 'turn_started', turn: 1, at: '2026-11-18T09:00:00Z', said: 'x' })
    socket.receive({ type: 'tool', turn: 1, call: 't1', name: 'check_draft', summary: '' })
    socket.receive({
      type: 'turn_ended', turn: 1, status: 'stopped', cost_usd: 0, message: null, undoable: false,
    }) // prettier-ignore
    expect(c.state.turns[0]!.tools[0]).toMatchObject({ ok: false, result: 'non finito' })
  })
})
