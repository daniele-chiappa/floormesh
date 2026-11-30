/** The widget studio's API: catalog, drafts, files, publishing (ADR-0018). */
import type {
  MeshGeneratorInfo,
  WidgetCatalog,
  WidgetDraft,
  WidgetEntry,
  WidgetPreview,
  WidgetUsage,
  WidgetVersionInfo,
} from '@floormesh/contracts'
import { http, ifMatch, send } from './http'

/** Fields with defaults on the server are optional here. */
export interface WidgetCreateInput {
  id: string
  name?: string | null
  kind?: string | null
  clone?: string | null
  /** `link` for a widget that draws links (ADR-0021). */
  type?: 'entity' | 'link'
}

export interface WidgetPreviewInput {
  entity?: {
    id?: string
    kind?: string | null
    status?: string | null
    attributes?: Record<string, unknown>
    tags?: string[]
  }
  events?: { rule: string; age?: number }[]
}

const base = (id: string) => `/api/widgets/${encodeURIComponent(id)}`

export function fetchCatalog(): Promise<WidgetCatalog> {
  return http.get<WidgetCatalog>('/api/widgets/catalog')
}

/** The procedural generators installed (ADR-0022), with their parts and parameters. */
export function fetchGenerators(): Promise<MeshGeneratorInfo[]> {
  return http.get<MeshGeneratorInfo[]>('/api/widgets/generators')
}

export function createWidget(body: WidgetCreateInput): Promise<WidgetDraft> {
  return http.post<WidgetDraft>('/api/widgets', body)
}

export function deleteWidget(id: string): Promise<void> {
  return http.delete<void>(base(id))
}

export function fetchDraft(id: string): Promise<WidgetDraft> {
  return http.get<WidgetDraft>(`${base(id)}/draft`)
}

/** Replace the draft's definition: an object (JSON) or YAML text. */
export function putSpec(
  id: string,
  spec: Record<string, unknown> | string,
  etag?: string,
): Promise<WidgetDraft> {
  const yaml = typeof spec === 'string'
  return send<WidgetDraft>('PUT', `${base(id)}/draft/spec`, yaml ? spec : JSON.stringify(spec), {
    'content-type': yaml ? 'application/yaml' : 'application/json',
    ...ifMatch(etag),
  })
}

export function putFile(id: string, name: string, data: Blob, etag?: string): Promise<WidgetDraft> {
  return send<WidgetDraft>('PUT', `${base(id)}/draft/files/${encodeURIComponent(name)}`, data, {
    'content-type': 'application/octet-stream',
    ...ifMatch(etag),
  })
}

export function deleteFile(id: string, name: string, etag?: string): Promise<WidgetDraft> {
  return send<WidgetDraft>(
    'DELETE',
    `${base(id)}/draft/files/${encodeURIComponent(name)}`,
    undefined,
    ifMatch(etag),
  )
}

/** The URL of a file of the draft (icons, templates), for the studio. */
export function draftFileUrl(id: string, name: string, etag?: string): string {
  return `${base(id)}/draft/files/${encodeURIComponent(name)}${etag ? `?v=${etag}` : ''}`
}

export function previewWidget(id: string, body: WidgetPreviewInput = {}): Promise<WidgetPreview> {
  return http.post<WidgetPreview>(`${base(id)}/preview`, body)
}

export function publishWidget(id: string): Promise<WidgetEntry> {
  return http.post<WidgetEntry>(`${base(id)}/publish`, {})
}

export function rollbackWidget(id: string, version: number): Promise<WidgetEntry> {
  return http.post<WidgetEntry>(`${base(id)}/rollback`, { version })
}

export function fetchVersions(id: string): Promise<WidgetVersionInfo[]> {
  return http.get<WidgetVersionInfo[]>(`${base(id)}/versions`)
}

export function fetchUsage(id: string): Promise<WidgetUsage> {
  return http.get<WidgetUsage>(`${base(id)}/usage`)
}
