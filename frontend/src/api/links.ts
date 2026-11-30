/** Cables through a view (ADR-0021): read with the view, changed with `links:edit`. */

import type {
  CableInfo,
  CableList,
  CableReport,
  FollowWalls,
  LinkChange,
  LinkRoute,
  LinkSpec,
  RoutePreview,
  WaypointList,
} from '@floormesh/contracts'
import { http, ifMatch, request } from './http'

type NewCable = Pick<LinkSpec, 'id' | 'a' | 'b'> & Partial<LinkSpec>
type Preview = Pick<RoutePreview, 'a' | 'b'> & Partial<RoutePreview>
type Follow = Pick<FollowWalls, 'a' | 'b' | 'walls'> & Partial<FollowWalls>

const base = (view: string) => `/api/views/${encodeURIComponent(view)}/links`
const one = (view: string, id: string) => `${base(view)}/${encodeURIComponent(id)}`

export const listCables = (view: string) => http.get<CableList>(base(view))
export const cableReport = (view: string) => http.get<CableReport>(`${base(view)}/report`)
/** Downloads of the report: cables (CSV, GeoJSON) and the bill of materials (CSV). */
export const reportUrls = (view: string) => ({
  csv: `${base(view)}/report.csv`,
  materials: `${base(view)}/materials.csv`,
  geojson: `${base(view)}/report.geojson`,
})
export const getCable = (view: string, id: string) => http.get<CableInfo>(one(view, id))
export const createCable = (view: string, spec: NewCable) => http.post<CableInfo>(base(view), spec)
export const changeCable = (view: string, id: string, change: LinkChange, revision?: number) =>
  request<CableInfo>('PATCH', one(view, id), change, ifMatch(revision?.toString()))
export const deleteCable = (view: string, id: string, revision?: number) =>
  request<void>('DELETE', one(view, id), undefined, ifMatch(revision?.toString()))
export const previewRoute = (view: string, body: Preview) =>
  http.post<LinkRoute>(`${base(view)}/route-preview`, body)
export const followWalls = (view: string, body: Follow) =>
  http.post<WaypointList>(`${base(view)}/follow-walls`, body)
export const pinCable = (view: string, id: string, revision?: number) =>
  request<CableInfo>('POST', `${one(view, id)}/pin`, undefined, ifMatch(revision?.toString()))
