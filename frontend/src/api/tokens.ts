import type { ApiTokenCreate, ApiTokenCreated, ApiTokenInfo } from '@floormesh/contracts'
import { http } from './http'

/** API tokens for machines (ADR 0031); instance administrators only. */
export const listTokens = () => http.get<ApiTokenInfo[]>('/api/tokens')

/** A new token: its secret is in this response, and never again. */
export const createToken = (body: ApiTokenCreate) => http.post<ApiTokenCreated>('/api/tokens', body)

export const revokeToken = (id: string) =>
  http.delete<ApiTokenInfo>(`/api/tokens/${encodeURIComponent(id)}`)
