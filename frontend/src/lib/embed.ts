/**
 * The embedded web client and its host page (ADR-0035): messages over `postMessage`,
 * `{ type: 'floormesh:…', v: 1, … }` (contracts/embed-protocol.md). The client talks
 * with its parent window only, and only when the parent's origin is one the server
 * trusts: it sends to that origin, never to `*`, and takes messages from it alone.
 */
import { exchangeToken, fetchMe } from '@/api/auth'
import type {
  EmbedFromHost,
  EmbedFromView,
  EmbedLocation,
  EmbedTool,
  TokenSessionInfo,
} from '@floormesh/contracts'

export const PROTOCOL = 1

/** What the host page sends (contracts: `EmbedFromHost`). */
export type HostMessage = EmbedFromHost

type Unversioned<T> = T extends unknown ? Omit<T, 'v'> : never
/** What the embedded client tells its host (contracts: `EmbedFromView`). */
export type ClientMessage = Unversioned<EmbedFromView>

/** A host's command to the map: everything but how it signs in. */
export type MapCommand = Exclude<HostMessage, { type: 'floormesh:token' | 'floormesh:session' }>

/** Why the map did not do a command. */
export interface Refusal {
  code: 'bad_message' | 'not_found' | 'search_failed' | 'locked'
  message: string
}

const TOOLS: readonly EmbedTool[] = ['alarms', 'places', 'rollcall', 'search']

/** Storage locations one highlight rings at most. */
export const MAX_HIGHLIGHTED = 500

/** Characters a search's query has at most. */
export const MAX_QUERY = 64

/** How long before its session ends the client asks for a newer token. */
export const RENEW_LEAD_MS = 120_000

/** The trusted origin of the page that frames this one, or `null` when there is none:
 * not framed, or framed by a page the server does not trust. */
export function hostOrigin(trusted: readonly string[]): string | null {
  if (window.parent === window) return null
  const seen: string[] = []
  if (document.referrer) seen.push(new URL(document.referrer).origin)
  const ancestors = window.location.ancestorOrigins
  if (ancestors?.length) seen.push(ancestors[0]!)
  return seen.find((origin) => trusted.includes(origin)) ?? null
}

export function tellHost(origin: string, message: ClientMessage): void {
  // Plain JSON data: reactive proxies cannot cross windows.
  const data: unknown = JSON.parse(JSON.stringify({ ...message, v: PROTOCOL }))
  window.parent.postMessage(data, origin)
}

const text = (value: unknown): value is string => typeof value === 'string'
const textOrNull = (value: unknown): value is string | null => value === null || text(value)

function isVersion1(data: unknown): data is { type: string } {
  const m = data as Record<string, unknown> | null
  return (
    typeof m === 'object' &&
    m !== null &&
    m.v === PROTOCOL &&
    text(m.type) &&
    m.type.startsWith('floormesh:')
  )
}

/** A host's message, checked and with its defaults; `null` when it is none of version 1. */
export function parseHostMessage(data: unknown): HostMessage | null {
  if (typeof data !== 'object' || data === null) return null
  const m = data as Record<string, unknown>
  if (m.v !== PROTOCOL) return null
  switch (m.type) {
    case 'floormesh:token':
      return text(m.token) ? { type: m.type, v: 1, token: m.token } : null
    case 'floormesh:session':
      return { type: m.type, v: 1 }
    case 'floormesh:select':
      if (!textOrNull(m.entity) || (m.open !== undefined && typeof m.open !== 'boolean'))
        return null
      return { type: m.type, v: 1, entity: m.entity, open: m.open ?? true }
    case 'floormesh:follow':
      return textOrNull(m.entity) ? { type: m.type, v: 1, entity: m.entity } : null
    case 'floormesh:highlight': {
      const place = m.place as Record<string, unknown> | undefined | null
      const placed = place != null && text(place.id) && text(place.floor)
      const locations = m.locations == null ? null : locationsOf(m.locations)
      if (locations === undefined) return null
      const subjects = [text(m.entity), placed, locations !== null].filter(Boolean).length
      const duration = m.duration_ms ?? 5_000
      if (subjects !== 1 || typeof duration !== 'number' || duration < 0) return null
      const color = m.color ?? null
      if (color !== null && !(text(color) && /^#[0-9a-f]{6}$/i.test(color))) return null
      return {
        type: m.type,
        v: 1,
        entity: text(m.entity) ? m.entity : null,
        place: placed ? { id: place.id as string, floor: place.floor as string } : null,
        locations,
        duration_ms: Math.min(duration, 600_000),
        color: color?.toLowerCase() ?? null,
      }
    }
    case 'floormesh:search': {
      const query = text(m.query) ? m.query.trim() : ''
      if (!query || query.length > MAX_QUERY) return null
      if (m.show !== undefined && typeof m.show !== 'boolean') return null
      return { type: m.type, v: 1, query, show: m.show ?? true }
    }
    case 'floormesh:fit':
      return { type: m.type, v: 1 }
    case 'floormesh:walls':
      return m.mode === 'high' || m.mode === 'cut' || m.mode === 'low'
        ? { type: m.type, v: 1, mode: m.mode }
        : null
    case 'floormesh:open-window': {
      const tool = TOOLS.find((name) => name === m.tool) ?? null
      if ((tool === null) === !text(m.entity)) return null
      if (m.template !== undefined && !text(m.template)) return null
      return {
        type: m.type,
        v: 1,
        tool,
        entity: text(m.entity) ? m.entity : null,
        template: text(m.template) ? m.template : 'popup',
      }
    }
    default:
      return null
  }
}

/** Storage locations to ring, checked: `undefined` when they are not right. */
function locationsOf(value: unknown): EmbedLocation[] | undefined {
  if (!Array.isArray(value) || !value.length || value.length > MAX_HIGHLIGHTED) return undefined
  const locations: EmbedLocation[] = []
  for (const item of value as unknown[]) {
    const l = item as Record<string, unknown> | null
    if (typeof l !== 'object' || l === null || !text(l.code) || !l.code) return undefined
    const map = l.map ?? null
    const floor = l.floor ?? null
    if (!textOrNull(map) || !textOrNull(floor)) return undefined
    locations.push({ code: l.code, map, floor })
  }
  return locations
}

/**
 * Listens to the host page's messages; the returned function stops. `invalid` hears of
 * the version 1 messages that are not right (an unknown `type`, a field missing).
 */
export function onHost(
  origin: string,
  handler: (message: HostMessage) => void,
  invalid?: (type: string) => void,
): () => void {
  const listen = (event: MessageEvent): void => {
    if (event.source !== window.parent || event.origin !== origin) return
    const message = parseHostMessage(event.data)
    if (message) handler(message)
    else if (invalid && isVersion1(event.data)) invalid(event.data.type)
  }
  window.addEventListener('message', listen)
  return () => window.removeEventListener('message', listen)
}

/**
 * Signing in through the host: asks for a token, exchanges each that comes for a session
 * bound to it (ADR-0034), and asks for a newer one before that session ends. A host that
 * signed in itself says `floormesh:session` instead: its session's cookie is the view's,
 * on the same site, and the host keeps it renewed (ADR-0070). `signedIn` hears of the
 * session from a token, or `null` for the host's. The returned function stops.
 */
export function signInThroughHost(
  origin: string,
  signedIn: (session: TokenSessionInfo | null) => void,
): () => void {
  let timer: ReturnType<typeof setTimeout> | undefined
  const stop = onHost(origin, (message) => {
    if (message.type === 'floormesh:session') {
      clearTimeout(timer) // the host renews it
      fetchMe().then(
        (user) => {
          if (user) signedIn(null)
          else
            tellHost(origin, {
              type: 'floormesh:error',
              code: 'not_signed_in',
              message:
                "The page's FloorMesh session does not reach the view: FloorMesh and the page must be on the same site.",
            })
        },
        (failure: unknown) =>
          tellHost(origin, {
            type: 'floormesh:error',
            code: 'not_signed_in',
            message: failure instanceof Error ? failure.message : String(failure),
          }),
      )
      return
    }
    if (message.type !== 'floormesh:token') return
    exchangeToken(message.token).then(
      (session) => {
        clearTimeout(timer)
        const wait = Math.max(5_000, Date.parse(session.expires_at) - Date.now() - RENEW_LEAD_MS)
        timer = setTimeout(
          () =>
            tellHost(origin, { type: 'floormesh:token-expiring', expires_at: session.expires_at }),
          wait,
        )
        signedIn(session)
      },
      (failure: unknown) =>
        tellHost(origin, {
          type: 'floormesh:error',
          code: 'token_refused',
          message: failure instanceof Error ? failure.message : String(failure),
        }),
    )
  })
  tellHost(origin, { type: 'floormesh:auth-required' })
  return () => {
    clearTimeout(timer)
    stop()
  }
}
