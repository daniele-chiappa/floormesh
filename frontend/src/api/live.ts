/**
 * The live connection (`contracts/ws-protocol.md`): subscribe to a view, or follow a map's
 * draft, hand every message to the caller, reconnect when that makes sense.
 *
 * The close codes decide: `view_changed` (4409) and transient failures
 * (network, shutdown, limits) reconnect with backoff; a dead share link, a
 * missing view or a refused session (4404, 4410, 4401, 4403, 4400) stop.
 */

import type { WsErrorCode, WsMessage } from '@floormesh/contracts'

export const PROTOCOL_VERSION = 1

export type LiveTarget = { view: string } | { share: string; password?: string }

/** A target, and only some of its entities (by the ids the view shows) when `entities` is
 * given; or a map whose draft its editors follow (`draft` messages, iteration 16). */
export type LiveSubscription = (LiveTarget & { entities?: readonly string[] }) | { map: string }

export interface LiveHandlers {
  message(message: WsMessage): void
  /** The connection closed; `retry` says whether it will reconnect. */
  closed?(info: { code: number; reason: string; error: WsErrorCode | null; retry: boolean }): void
  /** Subscribed again after a `view_changed` close: reload the view and its scenes. */
  viewChanged?(): void
}

const STOP_CODES = new Set([4400, 4401, 4403, 4404, 4410])
const MAX_DELAY = 30_000

export function liveUrl(location: Pick<Location, 'protocol' | 'host'> = window.location): string {
  return `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}/ws`
}

export class LiveClient {
  private socket: WebSocket | null = null
  private stopped = false
  private attempt = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private lastError: WsErrorCode | null = null

  constructor(
    private readonly target: LiveSubscription,
    private readonly handlers: LiveHandlers,
    private readonly url: string = liveUrl(),
    private readonly createSocket: (url: string) => WebSocket = (u) => new WebSocket(u),
  ) {}

  start(): void {
    this.stopped = false
    this.connect()
  }

  stop(): void {
    this.stopped = true
    if (this.timer) clearTimeout(this.timer)
    this.socket?.close(1000, 'bye')
    this.socket = null
  }

  private connect(): void {
    const socket = this.createSocket(this.url)
    this.socket = socket
    this.lastError = null
    socket.onopen = () => {
      socket.send(JSON.stringify({ type: 'subscribe', protocol: PROTOCOL_VERSION, ...this.target }))
    }
    socket.onmessage = (event: MessageEvent<string>) => {
      const message = JSON.parse(event.data) as WsMessage
      if (message.type === 'snapshot') {
        if (message.protocol !== PROTOCOL_VERSION) {
          this.stopped = true
          socket.close(1000, 'unsupported protocol')
          return
        }
        this.attempt = 0
      }
      if (message.type === 'draft' && message.change === 'current') this.attempt = 0
      if (message.type === 'error') this.lastError = message.code
      this.handlers.message(message)
    }
    socket.onclose = (event: CloseEvent) => {
      if (this.socket !== socket) return
      this.socket = null
      const retry = !this.stopped && !STOP_CODES.has(event.code)
      this.handlers.closed?.({
        code: event.code,
        reason: event.reason,
        error: this.lastError,
        retry,
      })
      if (!retry) return
      const changed = event.code === 4409
      const delay = changed ? 0 : Math.min(MAX_DELAY, 1000 * 2 ** this.attempt++)
      this.timer = setTimeout(() => {
        if (changed) this.handlers.viewChanged?.()
        this.connect()
      }, delay)
    }
  }
}
