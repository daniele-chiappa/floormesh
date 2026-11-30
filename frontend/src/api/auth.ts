import type { AuthConfig, CurrentUser, SessionInfo, TokenSessionInfo } from '@floormesh/contracts'
import { ApiError, http } from './http'

export function fetchAuthConfig(): Promise<AuthConfig> {
  return http.get<AuthConfig>('/api/auth/config')
}

/**
 * The signed-in user, or `null`: asked of `/api/auth/session`, which answers `null` without
 * an error when no one is signed in, so that the browser logs nothing (`/me` answers 401).
 */
export async function fetchMe(): Promise<CurrentUser | null> {
  try {
    return (await http.get<SessionInfo>('/api/auth/session')).user
  } catch (error) {
    if (error instanceof ApiError && (error.status === 401 || error.status === 503)) return null
    throw error
  }
}

export function login(identifier: string, password: string): Promise<CurrentUser> {
  return http.post<CurrentUser>('/api/auth/login', { identifier, password })
}

export function logout(): Promise<void> {
  return http.post<void>('/api/auth/logout')
}

/** The language you choose for the interface, on every device (ADR-0074); `null`: the browser's. */
export function chooseLocale(locale: string | null): Promise<void> {
  return http.put<void>('/api/auth/me/locale', { locale })
}

/** Change your own password; your other sessions are signed out. */
export function changePassword(current: string, next: string): Promise<void> {
  return http.post<void>('/api/auth/password', {
    current_password: current,
    new_password: next,
  })
}

/** An issuer's access token for a FloorMesh session bound to it (ADR 0034): what an
 * embedded view does with the token its host page hands it. */
export function exchangeToken(token: string): Promise<TokenSessionInfo> {
  return http.post<TokenSessionInfo>('/api/auth/token-exchange', undefined, {
    Authorization: `Bearer ${token}`,
  })
}
