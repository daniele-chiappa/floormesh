/**
 * Where FloorMesh is, and how the components sign in (docs/embedding.md). With a
 * `token`, the person's access token from the intranet's identity service (ADR-0034),
 * they exchange it for a FloorMesh session bound to it, and renew that session before
 * it ends. Without one, they use the session the browser already has. Either way the
 * session is FloorMesh's cookie, which reaches FloorMesh from a page of the same site.
 */
import { CSRF_HEADER } from '@/api/http'
import { LiveClient, type LiveHandlers, type LiveSubscription } from '@/api/live'
import type { TokenSessionInfo } from '@floormesh/contracts'

export interface FloorMeshOptions {
  /**
   * FloorMesh's address, such as `https://floormesh.example.com`; by default, the one
   * this script comes from.
   */
  server?: string
  /** Gives the person's access token: a JSON Web Token of an issuer FloorMesh trusts. */
  token?: () => string | Promise<string>
}

/** How long before the session ends the components ask for a newer token. */
export const RENEW_LEAD_MS = 120_000

let options: FloorMeshOptions = {}
let signedIn: Promise<void> | null = null
let renewal: ReturnType<typeof setTimeout> | undefined

/** Set where FloorMesh is and how to sign in; the components connected already connect again. */
export function configure(next: FloorMeshOptions): void {
  options = { ...next }
  signedIn = null
  clearTimeout(renewal)
  for (const listener of listeners) listener()
}

const listeners = new Set<() => void>()

/** Hear of `configure`; the returned function stops. */
export function onConfigure(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** FloorMesh's address, without a trailing slash. */
export function server(): string {
  return (options.server ?? new URL(import.meta.url).origin).replace(/\/+$/, '')
}

/** The person's access token, when FloorMesh was configured with a way to get it. */
export function accessToken(): Promise<string> | null {
  const token = options.token
  return token ? Promise.resolve().then(token) : null
}

/** Whether the components sign in with a token (rather than the browser's own session). */
export function withToken(): boolean {
  return !!options.token
}

/** A session for the components: from the token when there is one, renewed in time. */
export function session(): Promise<void> {
  if (!options.token) return Promise.resolve()
  signedIn ??= exchange().catch((failure: unknown) => {
    signedIn = null
    throw failure
  })
  return signedIn
}

async function exchange(): Promise<void> {
  const token = await accessToken()!
  const response = await fetch(`${server()}/api/auth/token-exchange`, {
    method: 'POST',
    credentials: 'include',
    headers: { Authorization: `Bearer ${token}` },
  })
  if (!response.ok) throw new Error(await failure(response))
  const { expires_at } = (await response.json()) as TokenSessionInfo
  clearTimeout(renewal)
  const wait = Math.max(5_000, Date.parse(expires_at) - Date.now() - RENEW_LEAD_MS)
  renewal = setTimeout(() => {
    signedIn = exchange()
    signedIn.catch(() => (signedIn = null))
  }, wait)
}

async function failure(response: Response): Promise<string> {
  try {
    const { detail } = (await response.json()) as { detail?: unknown }
    if (typeof detail === 'string') return detail
  } catch {
    // not JSON
  }
  return `HTTP ${response.status}`
}

/** GET a FloorMesh API path (`/api/…`) with the session, as JSON or text. */
export async function get<T>(path: string, as: 'json' | 'text' = 'json'): Promise<T> {
  await session()
  const response = await fetch(`${server()}${path}`, {
    credentials: 'include',
    headers: { [CSRF_HEADER]: '1' },
  })
  if (!response.ok) throw new Error(await failure(response))
  return (as === 'json' ? response.json() : response.text()) as Promise<T>
}

/** POST JSON to a FloorMesh API path (`/api/…`) with the session; its JSON answer. */
export async function post<T>(path: string, body: unknown): Promise<T> {
  await session()
  const response = await fetch(`${server()}${path}`, {
    method: 'POST',
    credentials: 'include',
    headers: { [CSRF_HEADER]: '1', 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) throw new Error(await failure(response))
  return (await response.json()) as T
}

/** Watch a view (some of its entities) over the WebSocket once signed in; the returned function stops. */
export function watch(subscription: LiveSubscription, handlers: LiveHandlers): () => void {
  let client: LiveClient | null = null
  let stopped = false
  const url = `${server().replace(/^http/, 'ws')}/ws`
  session().then(
    () => {
      if (stopped) return
      client = new LiveClient(subscription, handlers, url)
      client.start()
    },
    (error: unknown) =>
      handlers.closed?.({
        code: 4401,
        reason: error instanceof Error ? error.message : String(error),
        error: 'unauthenticated',
        retry: false,
      }),
  )
  return () => {
    stopped = true
    client?.stop()
  }
}
