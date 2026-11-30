/**
 * Typed HTTP calls to the backend: same origin, JSON, the CSRF header on every
 * request, errors as `ApiError` with the server's `detail`.
 */

export const CSRF_HEADER = 'X-FloorMesh-Request'

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly passwordRequired = false,
  ) {
    super(message)
  }
}

export async function request<T>(
  method: string,
  url: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  return send<T>(
    method,
    url,
    body === undefined ? undefined : JSON.stringify(body),
    body === undefined ? headers : { 'content-type': 'application/json', ...headers },
  )
}

/** A request with a raw body (YAML documents, uploaded files). */
export async function send<T>(
  method: string,
  url: string,
  body: BodyInit | undefined,
  headers: Record<string, string> = {},
): Promise<T> {
  const response = await fetch(url, {
    method,
    credentials: 'same-origin',
    headers: { [CSRF_HEADER]: '1', ...headers },
    body,
  })
  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    let passwordRequired = false
    try {
      const data = (await response.json()) as { detail?: unknown; password_required?: boolean }
      if (typeof data.detail === 'string') detail = data.detail
      passwordRequired = data.password_required === true
    } catch {
      // not JSON: keep the status
    }
    throw new ApiError(response.status, detail, passwordRequired)
  }
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

/** A GET that also returns the response's `ETag` (without quotes), for `If-Match` later. */
export async function getTagged<T>(url: string): Promise<{ data: T; etag: string | null }> {
  const response = await fetch(url, { credentials: 'same-origin', headers: { [CSRF_HEADER]: '1' } })
  if (!response.ok) {
    let detail = `HTTP ${response.status}`
    try {
      const data = (await response.json()) as { detail?: unknown }
      if (typeof data.detail === 'string') detail = data.detail
    } catch {
      // not JSON: keep the status
    }
    throw new ApiError(response.status, detail)
  }
  const etag = response.headers.get('etag')?.replace(/^W\//, '').replace(/"/g, '') ?? null
  return { data: (await response.json()) as T, etag }
}

/** `If-Match` for a saved ETag; no header without one (the last write wins). */
export function ifMatch(etag: string | null | undefined): Record<string, string> {
  return etag ? { 'if-match': `"${etag}"` } : {}
}

export const http = {
  get: <T>(url: string, headers?: Record<string, string>) =>
    request<T>('GET', url, undefined, headers),
  post: <T>(url: string, body?: unknown, headers?: Record<string, string>) =>
    request<T>('POST', url, body, headers),
  patch: <T>(url: string, body?: unknown) => request<T>('PATCH', url, body),
  put: <T>(url: string, body?: unknown) => request<T>('PUT', url, body),
  delete: <T>(url: string) => request<T>('DELETE', url),
}
