import type {
  CertificateInfo,
  ConnectorCheck,
  ConnectorDeliveries,
  ConnectorHealth,
  ConnectorInstance,
  ConnectorInstanceInfo,
  ConnectorLogEntry,
  ConnectorProbe,
  ConnectorTypeInfo,
  MappingTrial,
  OpcUaBrowse,
} from '@floormesh/contracts'
import { getTagged, http, ifMatch, request } from './http'

/** Connector instances (ADR 0032): anyone signed in reads, `connectors:manage` writes. */
const INSTANCES = '/api/connectors/instances'

const one = (id: string) => `${INSTANCES}/${encodeURIComponent(id)}`

export const listHealth = () => http.get<ConnectorHealth[]>('/api/connectors')
export const listTypes = () => http.get<ConnectorTypeInfo[]>('/api/connectors/types')
export const listInstances = () => http.get<ConnectorInstanceInfo[]>(INSTANCES)
export const fetchInstance = (id: string) => getTagged<ConnectorInstanceInfo>(one(id))
export const fetchLog = (id: string) => http.get<ConnectorLogEntry[]>(`${one(id)}/log`)
/** An outbound instance's latest deliveries through its outbox (ADR-0042). */
export const fetchDeliveries = (id: string) =>
  http.get<ConnectorDeliveries>(`${one(id)}/deliveries`)

export const createInstance = (definition: ConnectorInstance) =>
  http.post<ConnectorInstanceInfo>(INSTANCES, definition)

export const updateInstance = (definition: ConnectorInstance, etag: string | null) =>
  request<ConnectorInstanceInfo>('PUT', one(definition.id), definition, ifMatch(etag))

export const deleteInstance = (id: string, etag: string | null) =>
  request<void>('DELETE', one(id), undefined, ifMatch(etag))

export const checkInstance = (definition: ConnectorInstance) =>
  http.post<ConnectorCheck>(`${INSTANCES}/check`, definition)

/** Try the connection the definition describes; nothing is saved. */
export const testInstance = (definition: ConnectorInstance) =>
  http.post<ConnectorProbe>(`${INSTANCES}/test`, definition)

/** What an MQTT message would become with the definition; nothing is saved. */
export const tryMapping = (definition: ConnectorInstance, topic: string, payload: string) =>
  http.post<MappingTrial>(`${INSTANCES}/try-mapping`, { definition, topic, payload })

export const takeOver = (id: string) => http.post<ConnectorInstanceInfo>(`${one(id)}/take-over`)
export const restartInstance = (id: string) =>
  http.post<ConnectorInstanceInfo>(`${one(id)}/restart`)

/** FloorMesh's certificate as an OPC UA application (ADR-0054), for servers to trust. */
export const fetchOpcUaCertificate = () =>
  http.get<CertificateInfo>('/api/connectors/opcua/certificate')
export const renewOpcUaCertificate = () =>
  http.post<CertificateInfo>('/api/connectors/opcua/certificate/renew')
export const OPCUA_CERTIFICATE_FILE = '/api/connectors/opcua/certificate.der'

/** The children of a node of the server an `opcua` definition names (the Objects folder
 * without one), reached with its security; nothing is saved. */
export const browseOpcUa = (definition: ConnectorInstance, node: string | null) =>
  http.post<OpcUaBrowse>('/api/connectors/opcua/browse', { definition, node })
