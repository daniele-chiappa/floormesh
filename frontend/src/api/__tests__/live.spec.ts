import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { LiveClient, liveUrl } from '../live'

class FakeSocket {
  static last: FakeSocket
  sent: string[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onclose: ((event: { code: number; reason: string }) => void) | null = null
  constructor(readonly url: string) {
    FakeSocket.last = this
  }
  send(data: string) {
    this.sent.push(data)
  }
  close() {}
  open() {
    this.onopen?.()
  }
  receive(message: object) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }
  shut(code: number, reason = '') {
    this.onclose?.({ code, reason })
  }
}

describe('live client', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  const make = (target: ConstructorParameters<typeof LiveClient>[0]) => {
    const messages: object[] = []
    const closes: object[] = []
    let changed = 0
    const client = new LiveClient(
      target,
      {
        message: (m) => messages.push(m),
        closed: (c) => closes.push(c),
        viewChanged: () => changed++,
      },
      'ws://test/ws',
      (url) => new FakeSocket(url) as unknown as WebSocket,
    )
    return { client, messages, closes, changed: () => changed }
  }

  it('builds the URL from the page', () => {
    expect(liveUrl({ protocol: 'https:', host: 'plant.example.com' })).toBe(
      'wss://plant.example.com/ws',
    )
    expect(liveUrl({ protocol: 'http:', host: 'localhost:5173' })).toBe('ws://localhost:5173/ws')
  })

  it('subscribes once open and passes messages on', () => {
    const { client, messages } = make({ share: 'tok', password: 'pw' })
    client.start()
    FakeSocket.last.open()
    FakeSocket.last.receive({ type: 'snapshot', protocol: 1, seq: 1, entities: [] })

    expect(JSON.parse(FakeSocket.last.sent[0]!)).toEqual({
      type: 'subscribe',
      protocol: 1,
      share: 'tok',
      password: 'pw',
    })
    expect(messages).toHaveLength(1)
  })

  it('names the entities it wants, when only some', () => {
    const { client } = make({ view: 'logistics-agv', entities: ['agv-02'] })
    client.start()
    FakeSocket.last.open()

    expect(JSON.parse(FakeSocket.last.sent[0]!)).toEqual({
      type: 'subscribe',
      protocol: 1,
      view: 'logistics-agv',
      entities: ['agv-02'],
    })
  })

  it('reconnects on transient closes and resubscribes at once on view changes', () => {
    const { client, closes, changed } = make({ view: 'logistics-agv' })
    client.start()
    const first = FakeSocket.last
    first.shut(1006)
    expect(closes).toEqual([{ code: 1006, reason: '', error: null, retry: true }])
    vi.advanceTimersByTime(1000)
    const second = FakeSocket.last
    expect(second).not.toBe(first)
    second.receive({ type: 'error', code: 'view_changed', message: 'x' })
    second.shut(4409, 'view_changed')
    vi.advanceTimersByTime(0)
    expect(changed()).toBe(1)
    expect(FakeSocket.last).not.toBe(second)
  })

  it('tries again, later and later, while the server is busy', () => {
    const { client, closes } = make({ view: 'logistics-agv' })
    client.start()
    const first = FakeSocket.last
    first.receive({ type: 'error', code: 'server_busy', message: 'more work than time' })
    first.shut(4503, 'server_busy')
    expect(closes).toEqual([
      { code: 4503, reason: 'server_busy', error: 'server_busy', retry: true },
    ])
    vi.advanceTimersByTime(1000)
    const second = FakeSocket.last
    expect(second).not.toBe(first)
    second.shut(4503, 'server_busy')
    vi.advanceTimersByTime(1000)
    expect(FakeSocket.last).toBe(second) // backing off: 2 s the second time
    vi.advanceTimersByTime(1000)
    expect(FakeSocket.last).not.toBe(second)
  })

  it('stops when access ended', () => {
    const { client, closes } = make({ share: 'tok' })
    client.start()
    const socket = FakeSocket.last
    socket.receive({ type: 'error', code: 'access_ended', message: 'revoked' })
    socket.shut(4410, 'access_ended')
    vi.advanceTimersByTime(60_000)

    expect(closes).toEqual([
      { code: 4410, reason: 'access_ended', error: 'access_ended', retry: false },
    ])
    expect(FakeSocket.last).toBe(socket)
  })

  it('refuses another protocol version', () => {
    const { client, messages } = make({ view: 'v' })
    client.start()
    FakeSocket.last.receive({ type: 'snapshot', protocol: 2, seq: 1, entities: [] })
    expect(messages).toEqual([])
  })
})
