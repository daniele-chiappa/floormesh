/** Evacuations and their roll call (ADR-0028), through a view. */

import type { Evacuation } from '@floormesh/contracts'
import { http } from './http'

const url = (view: string) => `/api/views/${encodeURIComponent(view)}/evacuation`

export const fetchEvacuation = (view: string) => http.get<Evacuation>(url(view))

export const callEvacuation = (view: string, note?: string) =>
  http.post<Evacuation>(url(view), { note: note || null })

export const endEvacuation = (view: string) => http.delete<Evacuation>(url(view))

/** Out of the roll call and no longer clocked in: someone counted who is not inside. */
export const checkOut = (view: string, badge: string) =>
  http.post<Evacuation>(`${url(view)}/people/${encodeURIComponent(badge)}/out`)
