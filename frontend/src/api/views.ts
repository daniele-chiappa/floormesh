import type {
  ConnectorHealth,
  FloorScene,
  ShareCreated,
  ShareLinkInfo,
  SharedView,
  ViewCheck,
  ViewInfo,
  ViewTeams,
} from '@floormesh/contracts'
import { http, send } from './http'

export function listViews(): Promise<ViewInfo[]> {
  return http.get<ViewInfo[]>('/api/views')
}

/** At most this many views of a map are asked for their entities. */
const VIEWS_ASKED = 20

/**
 * Ids of the live entities the views of this map show, to suggest the devices of
 * a door in the map editor; none when no view shows it. Each view shows its own
 * kinds (a view of doors has no sensors), so all of them are asked, in one query.
 */
export async function entityIdsOfMap(map: string): Promise<string[]> {
  const views = (await listViews()).filter((v) => v.spec.maps.includes(map)).slice(0, VIEWS_ASKED)
  if (!views.length) return []
  const params = views.map((_, i) => `$v${i}: String!`).join(', ')
  const fields = views.map((_, i) => `v${i}: view(slug: $v${i}) { live { entities { id } } }`)
  const answer = await http.post<{
    data?: Record<string, { live?: { entities?: { id: string }[] } } | null>
  }>('/graphql', {
    query: `query(${params}) { ${fields.join(' ')} }`,
    variables: Object.fromEntries(views.map((v, i) => [`v${i}`, v.slug])),
  })
  const ids = Object.values(answer.data ?? {}).flatMap((v) => v?.live?.entities ?? [])
  return [...new Set(ids.map((e) => e.id))].sort()
}

export function fetchView(slug: string): Promise<ViewInfo> {
  return http.get<ViewInfo>(`/api/views/${encodeURIComponent(slug)}`)
}

export function fetchViewScene(slug: string, floor: string): Promise<FloorScene> {
  return http.get<FloorScene>(
    `/api/views/${encodeURIComponent(slug)}/floors/${encodeURIComponent(floor)}/scene.json`,
  )
}

/** What a share link's page needs; `ApiError` with `passwordRequired` when protected. */
export function openShare(token: string, password?: string): Promise<SharedView> {
  return http.post<SharedView>(
    `/api/share/${encodeURIComponent(token)}`,
    password ? { password } : {},
  )
}

export function fetchSharedScene(
  token: string,
  floor: string,
  password?: string,
): Promise<FloorScene> {
  return http.get<FloorScene>(
    `/api/share/${encodeURIComponent(token)}/floors/${encodeURIComponent(floor)}/scene.json`,
    password ? { 'X-Share-Password': password } : {},
  )
}

export function listConnectors(): Promise<ConnectorHealth[]> {
  return http.get<ConnectorHealth[]>('/api/connectors')
}

const viewUrl = (slug: string) => `/api/views/${encodeURIComponent(slug)}`
const confirmQuery = (confirm: boolean) => (confirm ? '?confirm_public_persons=true' : '')

/** Create a view from its definition (an object, sent as JSON). */
export const createView = (spec: object, confirmPublicPersons = false) =>
  send<ViewInfo>('POST', `/api/views${confirmQuery(confirmPublicPersons)}`, JSON.stringify(spec), {
    'content-type': 'application/json',
  })

/** Replace a view's definition; `revision` refuses to overwrite someone else's change (412). */
export const updateView = (
  slug: string,
  spec: object,
  revision: number,
  confirmPublicPersons = false,
) =>
  send<ViewInfo>(
    'PUT',
    `${viewUrl(slug)}${confirmQuery(confirmPublicPersons)}`,
    JSON.stringify(spec),
    {
      'content-type': 'application/json',
      'if-match': `"${revision}"`,
    },
  )

export const deleteView = (slug: string) => http.delete<void>(viewUrl(slug))

/** Check a definition as saving it would, without saving. */
export const checkView = (spec: object, confirmPublicPersons = false) =>
  send<ViewCheck>(
    'POST',
    `/api/views/check${confirmQuery(confirmPublicPersons)}`,
    JSON.stringify(spec),
    {
      'content-type': 'application/json',
    },
  )

export const listShares = (slug: string) => http.get<ShareLinkInfo[]>(`${viewUrl(slug)}/shares`)

/** The teams that see a view, for whoever may change it. */
export const fetchViewTeams = (slug: string) => http.get<ViewTeams>(`${viewUrl(slug)}/teams`)
export const createShare = (
  slug: string,
  body: { label?: string; expires_at?: string; password?: string; embed: boolean },
) => http.post<ShareCreated>(`${viewUrl(slug)}/shares`, body)
export const revokeShare = (slug: string, id: string) =>
  http.delete<void>(`${viewUrl(slug)}/shares/${encodeURIComponent(id)}`)
