import type {
  ConnectorCheck,
  Integration,
  IntegrationCall,
  IntegrationInfo,
  IntegrationResult,
  JsonValue,
} from '@floormesh/contracts'
import { getTagged, http, ifMatch, request } from './http'

/** HTTP integrations (ADR-0036): everything needs `integrations:manage`. */
const INTEGRATIONS = '/api/integrations'

const one = (id: string) => `${INTEGRATIONS}/${encodeURIComponent(id)}`

export const listIntegrations = () => http.get<IntegrationInfo[]>(INTEGRATIONS)
export const fetchIntegration = (id: string) => getTagged<IntegrationInfo>(one(id))
export const fetchCalls = (id: string) => http.get<IntegrationCall[]>(`${one(id)}/log`)

export const createIntegration = (definition: Integration) =>
  http.post<IntegrationInfo>(INTEGRATIONS, definition)

export const updateIntegration = (definition: Integration, etag: string | null) =>
  request<IntegrationInfo>('PUT', one(definition.id), definition, ifMatch(etag))

export const deleteIntegration = (id: string, etag: string | null) =>
  request<void>('DELETE', one(id), undefined, ifMatch(etag))

export const checkIntegration = (definition: Integration) =>
  http.post<ConnectorCheck>(`${INTEGRATIONS}/check`, definition)

/** Call the definition as written, saved or not, with sample values: its answer. */
export const tryIntegration = (
  definition: Integration,
  values: Record<string, JsonValue>,
  entity: string | null,
) => http.post<IntegrationResult>(`${INTEGRATIONS}/try`, { definition, values, entity })
