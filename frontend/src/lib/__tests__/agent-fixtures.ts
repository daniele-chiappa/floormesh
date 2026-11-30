/** A WebSocket the tests drive: what the page sends is kept, the server's messages given. */
export class FakeSocket {
  static made: FakeSocket[] = []
  readyState = 0
  sent: Record<string, unknown>[] = []
  onopen: (() => void) | null = null
  onmessage: ((event: MessageEvent<string>) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null

  constructor(readonly url: string) {
    FakeSocket.made.push(this)
  }

  static get last(): FakeSocket {
    return FakeSocket.made[FakeSocket.made.length - 1]!
  }

  opened(): void {
    this.readyState = 1
    this.onopen?.()
  }

  /** The last message sent. */
  get latest(): Record<string, unknown> | undefined {
    return this.sent[this.sent.length - 1]
  }

  send(text: string): void {
    this.sent.push(JSON.parse(text) as Record<string, unknown>)
  }

  receive(message: Record<string, unknown>): void {
    this.onmessage?.({ data: JSON.stringify({ v: 1, ...message }) } as MessageEvent<string>)
  }

  close(code = 1000): void {
    if (this.readyState === 3) return
    this.readyState = 3
    this.onclose?.({ code, reason: '' } as CloseEvent)
  }
}

export const LIMITS = { model: 'claude-opus-5-5', max_turns: 40, max_budget_usd: 5 }

export function conversation(fields: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    type: 'conversation',
    id: 'c1',
    map: 'hall',
    status: 'idle',
    turns: [],
    cost_usd: 0,
    limits: LIMITS,
    undoable: null,
    ...fields,
  }
}
