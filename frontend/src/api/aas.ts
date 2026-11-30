/** Asset Administration Shells (ADR-0049): imported packages, and an entity's shell. */

import type { EntityShell, ShellSummary } from '@floormesh/contracts'
import { encodeId } from '@/lib/aas'
import { http, send } from './http'

export const PACKAGE_TYPE = 'application/asset-administration-shell-package+xml'

/** Every shell (instance administrators). */
export const listShells = () => http.get<ShellSummary[]>('/api/aas/shells')

/** Import an AASX package: its shells, added or replacing those of the same id. */
export const importPackage = (file: Blob) =>
  send<ShellSummary[]>('POST', '/api/aas/shells', file, { 'content-type': PACKAGE_TYPE })

export const deleteShell = (id: string) => http.delete<void>(`/api/aas/shells/${encodeId(id)}`)

const entityBase = (view: string, id: string) =>
  `/api/views/${encodeURIComponent(view)}/entities/${encodeURIComponent(id)}/shell`

/** The shell of an entity the view shows (404 when it has none). */
export const fetchEntityShell = (view: string, id: string) =>
  http.get<EntityShell>(entityBase(view, id))

/** Where one of its files is served. */
export const shellFileUrl = (view: string, id: string, path: string) =>
  `${entityBase(view, id)}/file?path=${encodeURIComponent(path)}`
