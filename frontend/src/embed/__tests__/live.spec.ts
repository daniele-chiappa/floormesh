import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { entity, widget } from '@floormesh/engine/fixtures'
import type { AlarmOccurrence } from '@floormesh/contracts'

import type { FloorMeshAlarms } from '../alarms'
import { configure } from '../connection'
import '../index'

const FLOORMESH = 'https://floormesh.example.com'

class FakeSocket {
  static last: FakeSocket
  sent: unknown[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: ((event: { code: number; reason: string }) => void) | null = null
  constructor(readonly url: string) {
    FakeSocket.last = this
  }
  send(data: string): void {
    this.sent.push(JSON.parse(data))
  }
  close(): void {}
  receive(message: object): void {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
}

const expires = new Date(Date.now() + 10 * 60_000).toISOString()

function serve(url: string, init?: RequestInit): Promise<Response> {
  if (url.endsWith('/api/auth/token-exchange')) {
    expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer eyJ.a.b')
    return Promise.resolve(Response.json({ user: {}, expires_at: expires, renewed: false }))
  }
  if (url === `${FLOORMESH}/api/widgets/agv-generic/files/popup.html`) {
    return Promise.resolve(new Response('<h3>{{id}}</h3><p>{{attributes.battery}} %</p>'))
  }
  return Promise.resolve(new Response('not found', { status: 404 }))
}

async function element<T extends HTMLElement>(name: string, attributes: Record<string, string>) {
  const made = document.createElement(name) as T
  for (const [key, value] of Object.entries(attributes)) made.setAttribute(key, value)
  document.body.append(made)
  await vi.advanceTimersByTimeAsync(1) // signs in, then connects
  FakeSocket.last.onopen?.()
  return made
}

const text = (element: HTMLElement) => element.shadowRoot!.querySelector('.body')!.textContent

function alarm(id: string, extra: Partial<AlarmOccurrence>): AlarmOccurrence {
  return {
    id,
    rule: 'battery-low',
    title: 'Battery low',
    priority: 'medium',
    subject: 'agv-02',
    subject_type: 'entity',
    active: true,
    acknowledged: false,
    raised_at: '2026-10-02T10:00:00Z',
    acknowledged_at: null,
    acknowledged_by: null,
    note: null,
    returned_at: null,
    closed_at: null,
    shelved_until: null,
    silenced_at: null,
    assigned_to: null,
    escalation: 0,
    escalated_at: null,
    message: null,
    data: {},
    ...extra,
  }
}

describe('the light components', () => {
  let fetch: ReturnType<typeof vi.fn<typeof serve>>

  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    fetch = vi.fn<typeof serve>(serve)
    vi.stubGlobal('fetch', fetch)
    configure({ server: FLOORMESH, token: () => 'eyJ.a.b' })
  })
  afterEach(() => {
    document.body.innerHTML = ''
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  it('<floormesh-entity> shows one entity, live, with its template', async () => {
    const card = await element('floormesh-entity', { view: 'logistics-agv', entity: 'agv-02' })
    const updates: unknown[] = []
    card.addEventListener('floormesh-update', (e) => updates.push((e as CustomEvent).detail))
    const agv = entity('agv-02', 1, 2, '2026-10-02T10:00:00Z', {
      attributes: { battery: 80 },
      widget: widget({ templates: { popup: 'popup.html' } }),
    })

    expect(FakeSocket.last.url).toBe('wss://floormesh.example.com/ws')
    expect(FakeSocket.last.sent).toEqual([
      { type: 'subscribe', protocol: 1, view: 'logistics-agv', entities: ['agv-02'] },
    ])
    FakeSocket.last.receive({
      type: 'snapshot',
      protocol: 1,
      seq: 1,
      entities: [agv],
      alarms: [],
    })
    await vi.advanceTimersByTimeAsync(1)
    expect(card.shadowRoot!.querySelector('h3')!.textContent).toBe('agv-02')
    expect(text(card)).toBe('agv-0280 %')

    FakeSocket.last.receive({
      type: 'delta',
      seq: 2,
      entities: [{ ...agv, attributes: { battery: 79 } }],
    })
    await vi.advanceTimersByTimeAsync(1)
    expect(text(card)).toBe('agv-0279 %')
    FakeSocket.last.receive({ type: 'removed', seq: 3, ids: ['agv-02'], links: [] })
    await vi.advanceTimersByTimeAsync(1)
    expect(text(card)).toBe('Not in the view now.')

    expect(updates).toHaveLength(3)
    const templates = fetch.mock.calls.filter(([url]) => url.includes('/files/'))
    expect(templates).toHaveLength(1) // fetched once
  })

  it('<floormesh-entity> says why it shows nothing', async () => {
    const card = await element('floormesh-entity', { view: 'secret', entity: 'agv-02' })
    FakeSocket.last.receive({ type: 'error', code: 'not_found', message: 'unknown view' })
    FakeSocket.last.onclose?.({ code: 4404, reason: 'not_found' })
    expect(text(card)).toBe('This view does not exist, or you cannot see it.')
  })

  it('<floormesh-alarms> lists the open alarms, the most urgent first', async () => {
    const list = await element<FloorMeshAlarms>('floormesh-alarms', { view: 'control-room' })
    const picked: unknown[] = []
    list.addEventListener('floormesh-alarm-select', (e) =>
      picked.push((e as CustomEvent<{ alarm: AlarmOccurrence }>).detail.alarm.id),
    )

    expect(FakeSocket.last.sent).toEqual([
      { type: 'subscribe', protocol: 1, view: 'control-room', entities: [] },
    ])
    expect(text(list)).toBe('Connecting…')
    FakeSocket.last.receive({
      type: 'snapshot',
      protocol: 1,
      seq: 1,
      entities: [],
      alarms: [alarm('a1', {}), alarm('a2', { priority: 'urgent', title: 'Fault' })],
    })
    expect(list.list.map((a) => a.id)).toEqual(['a2', 'a1'])
    expect(list.shadowRoot!.querySelectorAll('li')).toHaveLength(2)

    FakeSocket.last.receive({ type: 'alarms', seq: 2, alarms: [], gone: ['a2'] })
    expect(list.list.map((a) => a.id)).toEqual(['a1'])
    list.shadowRoot!.querySelector('button')!.click()
    expect(picked).toEqual(['a1'])
    FakeSocket.last.receive({ type: 'alarms', seq: 3, alarms: [], gone: ['a1'] })
    expect(text(list)).toBe('No alarms.')
  })

  it('speak the language of their page, or their own lang', async () => {
    document.documentElement.lang = 'it-IT'
    try {
      const list = await element<FloorMeshAlarms>('floormesh-alarms', { view: 'control-room' })
      expect(text(list)).toBe('Connessione…')
      FakeSocket.last.receive({
        type: 'snapshot',
        protocol: 1,
        seq: 1,
        entities: [],
        alarms: [alarm('a1', { priority: 'urgent', acknowledged: true })],
      })
      expect(list.shadowRoot!.querySelector('.priority')!.textContent).toBe('urgente')
      expect(list.shadowRoot!.querySelector('.detail')!.textContent).toContain('preso in carico')
      FakeSocket.last.receive({ type: 'alarms', seq: 2, alarms: [], gone: ['a1'] })
      expect(text(list)).toBe('Nessun allarme.')

      // Its own `lang` wins, and a language FloorMesh does not speak gives English.
      const english = await element('floormesh-entity', { view: 'secret', entity: 'x', lang: 'en' })
      FakeSocket.last.receive({ type: 'error', code: 'not_found', message: 'unknown view' })
      FakeSocket.last.onclose?.({ code: 4404, reason: 'not_found' })
      expect(text(english)).toBe('This view does not exist, or you cannot see it.')
      const german = await element('floormesh-alarms', { view: 'v', lang: 'de' })
      expect(text(german)).toBe('Connecting…')
    } finally {
      document.documentElement.lang = ''
    }
  })
})

describe('<floormesh-card>', () => {
  let fetch: ReturnType<typeof vi.fn<typeof serve>>

  beforeEach(() => {
    vi.useFakeTimers()
    vi.stubGlobal('WebSocket', FakeSocket)
    fetch = vi.fn<typeof serve>((url, init) =>
      url.endsWith('/entities/agv-01/actions/stop')
        ? Promise.resolve(
            Response.json({ action: 'stop', effect: 'command', outcome: 'done', message: null }),
          )
        : url.endsWith('/api/widgets/agv-generic')
          ? Promise.resolve(
              Response.json({ spec: { actions: [{ id: 'resume', label: 'Resume' }] } }),
            )
          : serve(url, init),
    )
    vi.stubGlobal('fetch', fetch)
    configure({ server: FLOORMESH, token: () => 'eyJ.a.b' })
  })
  afterEach(() => {
    document.body.innerHTML = ''
    vi.unstubAllGlobals()
    vi.useRealTimers()
  })

  it('shows a card, live, and runs its buttons', async () => {
    const element_ = await element('floormesh-card', { view: 'production', card: 'card-1' })
    const actions: unknown[] = []
    element_.addEventListener('floormesh-action', (e) => actions.push((e as CustomEvent).detail))
    expect(FakeSocket.last.sent).toEqual([
      { type: 'subscribe', protocol: 1, view: 'production', entities: ['card-1'] },
    ])
    const card = entity('card-1', 1, 2, '2026-10-03T08:00:00Z', {
      kind: 'card',
      attributes: {
        title: 'Fleet',
        template: '<p>{{values.battery}} %</p>',
        buttons: [
          { entity: 'agv-01', action: 'stop', label: 'Stop agv-01' },
          { entity: 'agv-01', action: 'resume' },
        ],
      } as never,
      values: { battery: 81 } as never,
    })
    const view = { can_operate: true } as never
    FakeSocket.last.receive({ type: 'snapshot', protocol: 1, seq: 1, view, entities: [card] })
    await vi.advanceTimersByTimeAsync(1) // it subscribes again, with its buttons' entity
    expect(text(element_)).toBe('Fleet81 %Stop agv-01resume')
    const stop = () => element_.shadowRoot!.querySelector('button')!
    expect(stop().title).toBe('agv-01 is not in this view now')

    FakeSocket.last.onopen?.()
    expect(FakeSocket.last.sent).toEqual([
      { type: 'subscribe', protocol: 1, view: 'production', entities: ['card-1', 'agv-01'] },
    ])
    const STOP = { id: 'stop', label: 'Stop', effect: 'command', confirm: null, style: 'danger' }
    const agv = entity('agv-01', 3, 2, '2026-10-03T08:00:00Z', {
      widget: widget({ actions: [{ ...STOP, fields: [] }] as never }),
    })
    FakeSocket.last.receive({ type: 'snapshot', protocol: 1, seq: 1, view, entities: [card, agv] })
    await vi.advanceTimersByTimeAsync(1)
    expect(stop().disabled).toBe(false)
    expect(stop().dataset.style).toBe('danger')
    // Resume is not possible now: its label is the one its widget declares.
    const resume = element_.shadowRoot!.querySelector<HTMLButtonElement>('[name=action-resume]')!
    expect([resume.textContent, resume.disabled, resume.title]).toEqual([
      'Resume',
      true,
      'Not possible now',
    ])

    stop().click()
    await vi.advanceTimersByTimeAsync(1)
    const [url, init] = fetch.mock.calls.find(([u]) => u.includes('/actions/'))!
    expect(url).toBe(`${FLOORMESH}/api/views/production/entities/agv-01/actions/stop`)
    expect(JSON.parse(String(init?.body))).toEqual({ fields: {} })
    expect(element_.shadowRoot!.querySelector('.said')!.textContent).toBe('Stop agv-01: done')
    expect(actions).toEqual([
      {
        entity: 'agv-01',
        action: 'stop',
        outcome: { action: 'stop', effect: 'command', outcome: 'done', message: null },
      },
    ])

    // An entity's moves leave the buttons as they are: a click under way is not lost.
    const drawn = stop()
    FakeSocket.last.receive({ type: 'delta', seq: 2, entities: [{ ...agv, status: 'moving' }] })
    await vi.advanceTimersByTimeAsync(1)
    expect(stop()).toBe(drawn)
  })
})
