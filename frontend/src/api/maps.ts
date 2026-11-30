import type {
  BuildReport,
  DraftCheck,
  DraftInfo,
  DrawingAnalysis,
  DrawingEstimate,
  FillRequest,
  FillResult,
  FloorEdit,
  FloorEdited,
  FloorPreview,
  FloorScene,
  FloorsChanged,
  FloorsEdit,
  MapInfo,
  MapVersionInfo,
  MapViews,
  RoomsRequest,
  RoomsResult,
  UnionRequest,
  UnionResult,
  SketchDocument,
  TakenIds,
  Visibility,
} from '@floormesh/contracts'
import type { DrawingSource } from '@/lib/drawing-import'

import { getTagged, http, ifMatch, send } from './http'

const base = (slug: string) => `/api/maps/${encodeURIComponent(slug)}`

export const listMaps = () => http.get<MapInfo[]>('/api/maps')
export const fetchMap = (slug: string) => http.get<MapInfo>(base(slug))
export const createMap = (body: { slug: string; title: string; visibility: Visibility }) =>
  http.post<MapInfo>('/api/maps', body)
export const updateMap = (slug: string, body: { title?: string; visibility?: Visibility }) =>
  http.patch<MapInfo>(base(slug), body)
export const deleteMap = (slug: string) => http.delete<void>(base(slug))
export const listVersions = (slug: string) => http.get<MapVersionInfo[]>(`${base(slug)}/versions`)

/** The draft, created from the published version when there is none yet. */
export const openDraft = (slug: string) => http.get<DraftInfo>(`${base(slug)}/draft`)

/** Changes to the draft send its ETag, so that someone else's newer change is not overwritten. */
export const saveManifest = (slug: string, yaml: string, etag?: string | null) =>
  send<DraftInfo>('PUT', `${base(slug)}/draft/manifest`, yaml, {
    'content-type': 'application/yaml',
    ...ifMatch(etag),
  })

const filePath = (path: string) => path.split('/').map(encodeURIComponent).join('/')

export const uploadFile = (slug: string, path: string, file: Blob, etag?: string | null) =>
  send<DraftInfo>('PUT', `${base(slug)}/draft/files/${filePath(path)}`, file, {
    'content-type': file.type || 'application/octet-stream',
    ...ifMatch(etag),
  })

/** Floors added, changed or taken away: one revision of the draft. */
export const editFloors = (slug: string, edit: Partial<FloorsEdit>, etag?: string | null) =>
  send<FloorsChanged>('POST', `${base(slug)}/draft/floors`, JSON.stringify(edit), {
    'content-type': 'application/json',
    ...ifMatch(etag),
  })

/** The views showing the map: those you may read, and how many others. */
export const listMapViews = (slug: string) => http.get<MapViews>(`${base(slug)}/views`)

export const deleteFile = (slug: string, path: string, etag?: string | null) =>
  send<DraftInfo>('DELETE', `${base(slug)}/draft/files/${filePath(path)}`, undefined, ifMatch(etag))

/** What a DXF or DWG file of the draft holds, before any rule (ADR-0057): the first time,
 * as long as reading the file takes; then kept. */
export const analyseFile = (slug: string, path: string) =>
  http.get<DrawingAnalysis>(`${base(slug)}/draft/files/${filePath(path)}/analysis`)

/** What a source's fields would make of its file, imported as a build imports it. */
export const estimateSource = (slug: string, source: DrawingSource) =>
  http.post<DrawingEstimate>(`${base(slug)}/draft/estimate`, source)

const floorPath = (slug: string, floor: string) =>
  `${base(slug)}/draft/floors/${encodeURIComponent(floor)}`

/** A floor's sketch in the draft, and the draft's ETag. */
export const fetchSketch = (slug: string, floor: string) =>
  getTagged<SketchDocument>(`${floorPath(slug, floor)}/sketch`)

export const saveSketch = (
  slug: string,
  floor: string,
  sketch: SketchDocument,
  etag?: string | null,
) =>
  send<DraftInfo>('PUT', `${floorPath(slug, floor)}/sketch`, JSON.stringify(sketch), {
    'content-type': 'application/json',
    ...ifMatch(etag),
  })

/** A floor's sketch and what its drawings hide, changed at once (iteration 16): one
 * revision of the draft. */
export const editFloor = (slug: string, floor: string, edit: FloorEdit, etag?: string | null) =>
  send<FloorEdited>('POST', `${floorPath(slug, floor)}/edit`, JSON.stringify(edit), {
    'content-type': 'application/json',
    ...ifMatch(etag),
  })

/** Throw the draft away: a new one starts from the published version. */
export const discardDraft = (slug: string) => http.delete<DraftInfo>(`${base(slug)}/draft`)
/** Zone ids other published maps use: new zones must not take them (iteration 17). */
export const takenIds = (slug: string) => http.get<TakenIds>(`${base(slug)}/draft/taken`)

/** Build one floor of the draft for a preview; nothing is stored. */
export const previewFloor = (slug: string, floor: string) =>
  http.post<FloorPreview>(`${floorPath(slug, floor)}/build`)

/** The area a click lands in on a floor of the draft as last saved, gaps up to
 * `tolerance` metres closed (iteration 15); the floor is built as for the preview. */
export const fillArea = (slug: string, floor: string, request: FillRequest) =>
  http.post<FillResult>(`${floorPath(slug, floor)}/fill`, request)

/** A building's rooms and floor, worked out from the walls the editor has now (ADR-0062);
 * nothing is stored. */
export const buildingRooms = (slug: string, floor: string, request: RoomsRequest) =>
  http.post<RoomsResult>(`${floorPath(slug, floor)}/rooms`, request)

/** Areas united into zones of a use, the walls between them bridged (ADR-0062); nothing
 * is stored. */
export const zoneFromUnion = (slug: string, floor: string, request: UnionRequest) =>
  http.post<UnionResult>(`${floorPath(slug, floor)}/union`, request)

export const buildDraft = (slug: string) => http.post<BuildReport>(`${base(slug)}/draft/build`)

/** What publishing would refuse (errors), and what to look at (warnings), with the ids. */
export const checkDraft = (slug: string) => http.post<DraftCheck>(`${base(slug)}/draft/check`)
export const publishMap = (slug: string) => http.post<MapInfo>(`${base(slug)}/publish`)
export const rollbackMap = (slug: string, version: number) =>
  http.post<MapInfo>(`${base(slug)}/rollback`, { version })

export const fetchMapScene = (slug: string, floor: string, draft = false) =>
  http.get<FloorScene>(
    `${base(slug)}/floors/${encodeURIComponent(floor)}/scene.json${draft ? '?version=draft' : ''}`,
  )
