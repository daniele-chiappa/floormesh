import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { setLocale } from '@/i18n'
import { conversation, FakeSocket, LIMITS } from '@/lib/__tests__/agent-fixtures'
import AgentPanel from '../editor/AgentPanel.vue'

let listed: unknown[] = []

beforeEach(() => {
  FakeSocket.made = []
  listed = []
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ enabled: true, limits: LIMITS, conversations: listed })),
  )
})
afterEach(() => vi.unstubAllGlobals())

const STATUS = { enabled: true, limits: LIMITS, conversations: [], actions: false }

function panel(props: Record<string, unknown> = {}) {
  return mount(AgentPanel, {
    props: {
      slug: 'hall',
      status: STATUS,
      agentAt: null,
      mine: false,
      saveFirst: vi.fn<() => Promise<boolean>>(async () => true),
      ...props,
    },
  })
}

describe('the Agent panel', () => {
  it('saves first, opens a conversation with the first message, and shows the turn', async () => {
    const saveFirst = vi.fn<() => Promise<boolean>>(async () => true)
    const shown = panel({ saveFirst })
    expect(FakeSocket.made).toHaveLength(0) // nothing opened before a message
    await shown.find('textarea[name=agent-message]').setValue('Three rows of racks here.')
    await shown.find('form').trigger('submit')
    await flushPromises()
    expect(saveFirst).toHaveBeenCalled()
    const socket = FakeSocket.last
    socket.opened()
    expect(socket.sent).toEqual([{ type: 'open', v: 1, conversation: null }])
    socket.receive(conversation())
    await flushPromises()
    expect(socket.sent[1]).toMatchObject({ type: 'say', text: 'Three rows of racks here.' })

    socket.receive({
      type: 'turn_started',
      turn: 1,
      at: '2026-11-18T09:00:00Z',
      said: 'Three rows of racks here.',
    })
    socket.receive({ type: 'text', turn: 1, delta: '**Done**: 3 rows.' })
    socket.receive({ type: 'tool', turn: 1, call: 't1', name: 'arrange', summary: 'rows 3' })
    await flushPromises()
    expect(shown.find('button[name=agent-stop]').exists()).toBe(true)
    expect(shown.find('textarea').attributes('disabled')).toBeDefined()
    await shown.find('button[name=agent-stop]').trigger('click')
    expect(socket.latest).toEqual({ type: 'stop', v: 1 })

    socket.receive({ type: 'tool_result', turn: 1, call: 't1', ok: true, summary: '36 added' })
    socket.receive({
      type: 'turn_ended', turn: 1, status: 'stopped', cost_usd: 0.42, message: null, undoable: true,
    }) // prettier-ignore
    await flushPromises()
    const turn = shown.find('[data-turn="1"]')
    expect(turn.attributes('data-status')).toBe('stopped')
    expect(turn.find('.reply').html()).toContain('<strong>Done</strong>')
    expect(turn.find('.tools li').text()).toContain('arrange')
    expect(turn.find('.tools li').text()).toContain('36 added')
    expect(turn.find('.meta').text()).toContain('$0.42')
    expect(turn.find('.meta').text()).toContain('Stopped')
    expect(shown.find('.budget').text()).toContain('$0.42 of $5.00')
    await shown.find('button[name=agent-undo]').trigger('click')
    expect(socket.latest).toEqual({ type: 'undo', v: 1 })
  })

  it('goes on with the latest conversation, and waits while another agent works', async () => {
    const latest = {
      id: 'c9', status: 'idle', title: 'Trace the walls', turns: 2, cost_usd: 1,
      created_at: '2026-11-18T08:00:00Z', updated_at: '2026-11-18T08:30:00Z',
    } // prettier-ignore
    listed = [latest] // as the server lists them when the panel opens
    const shown = panel({ agentAt: { user: 'u2', by: 'Ada' } })
    await flushPromises()
    FakeSocket.last.opened()
    expect(FakeSocket.last.sent).toEqual([{ type: 'open', v: 1, conversation: 'c9' }])
    FakeSocket.last.receive(conversation({ id: 'c9', cost_usd: 1 }))
    await flushPromises()
    expect(shown.find('.note').text()).toContain("Ada's agent is at work")
    expect(shown.find('textarea').attributes('disabled')).toBeDefined()
  })

  it('sends what the editor shows and the drawings dropped on it', async () => {
    const upload = vi.fn<(file: File) => Promise<string>>(async (file) => `drawings/${file.name}`)
    const context = {
      floor: 'B1',
      selection: [{ id: 'r1', kind: 'rack' }],
      selected: 1,
      view_box: null,
    }
    const shown = panel({ upload, floor: 'B1', context: () => context })
    const plan = new File(['0\nSECTION'], 'plan.dxf')
    const photo = new File(['x'], 'photo.png')
    const drop = new Event('drop') as Event & { dataTransfer: unknown }
    drop.dataTransfer = { files: [plan, photo] }
    await shown.find('aside').element.dispatchEvent(drop)
    await flushPromises()
    expect(shown.findAll('.attached li span').map((li) => li.text())).toEqual(['plan.dxf'])
    expect(shown.find('.error').text()).toContain('Only DXF, DWG, SVG and GeoJSON')
    await shown.find('textarea[name=agent-message]').setValue('Trace these walls.')
    await shown.find('form').trigger('submit')
    await flushPromises()
    expect(upload).toHaveBeenCalledWith(plan)
    FakeSocket.last.opened()
    FakeSocket.last.receive(conversation())
    await flushPromises()
    expect(FakeSocket.last.sent[1]).toEqual({
      type: 'say', v: 1, text: 'Trace these walls.', context,
      attachments: [{ path: 'drawings/plan.dxf', floor: 'B1' }],
    }) // prettier-ignore
    expect(shown.findAll('.attached li')).toHaveLength(0)
  })

  it('does not start a turn over unsaved changes', async () => {
    const shown = panel({ saveFirst: vi.fn<() => Promise<boolean>>(async () => false) })
    await shown.find('textarea[name=agent-message]').setValue('Go.')
    await shown.find('form').trigger('submit')
    await flushPromises()
    expect(FakeSocket.made).toHaveLength(0)
    expect(shown.find('.error').text()).toContain('not saved')
  })

  it('in a live view, asks without drawings nor Undo and shows what the agent shows', async () => {
    const context = { floor: 'P1', time_zone: 'Europe/Rome' }
    const shown = mount(AgentPanel, {
      props: { slug: 'logistics', status: STATUS, on: 'view', context: () => context, closable: false },
    }) // prettier-ignore
    expect(shown.find('button[name=agent-attach]').exists()).toBe(false)
    expect(shown.find('button[name=agent-undo]').exists()).toBe(false)
    expect(shown.find('button[name=close-agent]').exists()).toBe(false)
    expect(shown.find('.empty').text()).toContain('changes nothing')
    await shown.find('textarea[name=agent-message]').setValue('Which AGV is blocked?')
    await shown.find('form').trigger('submit')
    await flushPromises()
    expect(shown.emitted('clear')).toHaveLength(1)
    const socket = FakeSocket.last
    expect(socket.url).toMatch(/\/api\/views\/logistics\/agent$/)
    socket.opened()
    socket.receive(conversation({ map: null, view: 'logistics' }))
    await flushPromises()
    expect(socket.sent[1]).toEqual({ type: 'say', v: 1, text: 'Which AGV is blocked?', context })
    socket.receive({ type: 'turn_started', turn: 1, at: '2026-11-19T08:00:00Z', said: 'x' })
    const what = { floor: 'P1', entities: ['agv-03'], places: [], locations: [], note: null }
    socket.receive({ type: 'show', turn: 1, shown: what })
    socket.receive({
      type: 'turn_ended', turn: 1, status: 'done', cost_usd: 0.1, message: null, undoable: false,
    }) // prettier-ignore
    await flushPromises()
    expect(shown.emitted('show')).toEqual([[what]])
    await shown.find('button[name=agent-show-again]').trigger('click')
    expect(shown.emitted('show')).toEqual([[what], [what]])
    await shown.setProps({ replayAt: '2026-11-19T07:00:00Z' })
    expect(shown.find('.replay').text()).toContain('answers about the view now')
  })

  it('in a live view with actions, shows what the agent proposes and sends the answer', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date('2026-11-20T08:00:18Z'))
    const shown = mount(AgentPanel, {
      props: { slug: 'logistics', status: { ...STATUS, actions: true }, on: 'view', closable: false },
    }) // prettier-ignore
    expect(shown.find('.empty').text()).toContain('nothing happens until you say yes')
    await shown.find('textarea[name=agent-message]').setValue('Mark the cart as loaded')
    await shown.find('form').trigger('submit')
    await flushPromises()
    const socket = FakeSocket.last
    socket.opened()
    socket.receive(conversation({ map: null, view: 'logistics' }))
    socket.receive({ type: 'turn_started', turn: 1, at: '2026-11-20T08:00:00Z', said: 'x' })
    const proposal = {
      id: 'p-1',
      action: { kind: 'entity_action', entity: 'cart-01', action: 'loaded', fields: {} },
      text: 'Loaded on cart-01',
      why: 'You asked for it.',
      shown: { floor: null, entities: ['cart-01'], places: [], locations: [], note: null },
      status: 'waiting',
      until: '2026-11-20T08:02:00Z',
      outcome: null,
      at: '2026-11-20T08:00:00Z',
    }
    socket.receive({ type: 'proposal', turn: 1, proposal })
    await flushPromises()
    const card = shown.find('.proposal')
    expect(card.find('.proposed').text()).toBe('Loaded on cart-01')
    expect(card.find('.agent-why').text()).toBe('Agent: “You asked for it.”')
    expect(card.find('.left').text()).toBe('waits 1:42')
    vi.advanceTimersByTime(1000)
    await flushPromises()
    expect(shown.find('.proposal .left').text()).toBe('waits 1:41')
    expect(shown.emitted('proposed')).toHaveLength(1) // the page brings the tab up
    expect(shown.emitted('show')).toEqual([
      [{ ...proposal.shown, note: 'Proposed: Loaded on cart-01' }],
    ])

    await shown.find('button[name=agent-do-it]').trigger('click')
    expect(socket.sent[socket.sent.length - 1]).toEqual({
      type: 'decide',
      v: 1,
      proposal: 'p-1',
      yes: true,
    })
    expect(shown.find('button[name=agent-do-it]').attributes('disabled')).toBeDefined()
    expect(shown.find('button[name=agent-no]').attributes('disabled')).toBeDefined()
    socket.receive({
      type: 'proposal',
      turn: 1,
      proposal: { ...proposal, status: 'done', outcome: 'done' },
    })
    await flushPromises()
    expect(shown.find('button[name=agent-do-it]').exists()).toBe(false)
    expect(shown.find('.proposal .outcome').text()).toBe('Done')
    socket.receive({
      type: 'proposal', turn: 1,
      proposal: { ...proposal, id: 'p-2', status: 'refused', outcome: 'already acknowledged by ada' },
    }) // prettier-ignore
    await flushPromises()
    expect(shown.findAll('.proposal .outcome').map((o) => o.text())).toEqual([
      'Done',
      'Refused: already acknowledged by ada',
    ])
    expect(shown.emitted('proposed')).toHaveLength(1) // it came ended: nothing to answer
    shown.unmount()
    vi.useRealTimers()
  })
})

describe("the Agent panel, in the person's language", () => {
  afterEach(() => {
    setLocale('en', false)
    vi.useRealTimers()
  })

  /** A live view whose agent may act, a turn under way, and a proposal it made. */
  async function proposing(fields: Record<string, unknown> = {}) {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
    vi.setSystemTime(new Date('2026-11-20T08:00:18Z'))
    const shown = mount(AgentPanel, {
      props: { slug: 'network', status: { ...STATUS, actions: true }, on: 'view', closable: false },
    }) // prettier-ignore
    await shown.find('textarea[name=agent-message]').setValue('[note] Note on cart-01')
    await shown.find('form').trigger('submit')
    await flushPromises()
    const socket = FakeSocket.last
    socket.opened()
    socket.receive(conversation({ map: null, view: 'network', cost_usd: 0.5 }))
    socket.receive({ type: 'turn_started', turn: 1, at: '2026-11-20T08:00:00Z', said: 'x' })
    const proposal = {
      id: 'p-1',
      action: { kind: 'entity_action', entity: 'cart-01', action: 'note', fields: {} },
      text: 'Note on cart-01 (Note: checked by the agent)',
      phrase: {
        key: 'entity.action',
        params: { action: 'Note', entity: 'cart-01', values: 'Note: checked by the agent' },
      },
      why: 'You asked for a note on the cart.',
      shown: { floor: null, entities: ['cart-01'], places: [], locations: [], note: null },
      status: 'waiting',
      until: '2026-11-20T08:02:00Z',
      outcome: null,
      outcome_phrase: null,
      at: '2026-11-20T08:00:00Z',
      ...fields,
    }
    socket.receive({ type: 'proposal', turn: 1, proposal })
    await flushPromises()
    return { shown, socket, proposal }
  }

  it('in English, writes a phrase as the server does, and acknowledges alarms', async () => {
    const { shown, proposal } = await proposing()
    expect(shown.find('.proposal .proposed').text()).toBe(proposal.text)
    expect(shown.emitted('show')).toEqual([
      [{ ...proposal.shown, note: `Proposed: ${proposal.text}` }],
    ])
    shown.unmount()
    const empty = mount(AgentPanel, {
      props: { slug: 'network', status: { ...STATUS, actions: true }, on: 'view', closable: false },
    }) // prettier-ignore
    expect(empty.find('.empty').text()).toContain('(“acknowledge this alarm”)')
    expect(empty.find('.empty').text()).not.toContain('in charge')
    empty.unmount()
  })

  it('speaks Italian: the panel, the proposal from its phrase, and how it ends', async () => {
    setLocale('it', false)
    const { shown, socket, proposal } = await proposing()
    expect(shown.find('h2').text()).toBe('Agente')
    expect(shown.find('.budget').text()).toBe('0,50\u00a0$ su 5,00\u00a0$')
    expect(shown.find('.budget').attributes('title')).toBe(
      'Il modello claude-opus-5-5, 40 passi per messaggio',
    )
    expect(shown.find('textarea').attributes('placeholder')).toBe(
      'Chiedi della vista… (Ctrl+Invio per inviare)',
    )
    const card = shown.find('.proposal')
    expect(card.attributes('aria-label')).toBe("Cosa propone l'agente")
    expect(card.find('.kicker').text()).toBe('Proposta')
    expect(card.find('.proposed').text()).toBe('Note su cart-01 (Note: checked by the agent)')
    expect(card.find('.agent-why').text()).toBe('Agente: «You asked for a note on the cart.»')
    expect(card.find('button[name=agent-do-it]').text()).toBe('Fallo')
    expect(card.find('button[name=agent-no]').text()).toBe('No')
    expect(card.find('button[name=agent-proposal-show]').text()).toBe('Mostra')
    expect(card.find('.left').text()).toBe('attende ancora 1:42')
    expect(shown.emitted('show')).toEqual([
      [{ ...proposal.shown, note: 'Proposta: Note su cart-01 (Note: checked by the agent)' }],
    ])

    const ended = (fields: Record<string, unknown>) =>
      socket.receive({ type: 'proposal', turn: 1, proposal: { ...proposal, ...fields } })
    ended({ status: 'done', outcome: 'done', outcome_phrase: { key: 'done.done', params: {} } })
    ended({
      id: 'p-2', status: 'done', outcome: 'acknowledged',
      outcome_phrase: { key: 'done.acknowledged', params: {} },
    }) // prettier-ignore
    ended({ id: 'p-3', status: 'refused', outcome: 'already acknowledged by ada' })
    ended({ id: 'p-4', status: 'declined', outcome: null })
    ended({ id: 'p-5', status: 'expired', outcome: null })
    ended({ id: 'p-6', status: 'done', outcome: 'its sirens silenced' }) // before phrases
    socket.receive({
      type: 'turn_ended', turn: 1, status: 'max_budget', cost_usd: 0.1, message: null, undoable: false,
    }) // prettier-ignore
    await flushPromises()
    expect(shown.findAll('.proposal .outcome').map((o) => o.text())).toEqual([
      'Fatto',
      'Fatto: preso in carico',
      'Respinto: already acknowledged by ada',
      'Hai detto no',
      'Nessuna risposta in tempo',
      'Fatto: its sirens silenced',
    ])
    expect(shown.find('.meta .status').text()).toBe('Budget esaurito')
    shown.unmount()
  })

  it('speaks Italian in the map editor too', async () => {
    setLocale('it', false)
    const shown = panel()
    expect(shown.find('.empty').text()).toContain('Ferma interrompe una richiesta')
    expect(shown.find('button[name=agent-undo]').text()).toBe("Annulla l'ultima richiesta")
    expect(shown.find('button[name=agent-attach]').text()).toBe('Allega')
    expect(shown.find('select option').text()).toBe('Nuova conversazione')
    const drop = new Event('drop') as Event & { dataTransfer: unknown }
    drop.dataTransfer = { files: [new File(['x'], 'photo.png')] }
    await shown.find('aside').element.dispatchEvent(drop)
    await flushPromises()
    expect(shown.find('.error').text()).toBe(
      'Con un messaggio vanno solo disegni DXF, DWG, SVG e GeoJSON.',
    )
  })
})
