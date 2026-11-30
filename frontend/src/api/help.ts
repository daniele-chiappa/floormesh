import type { HelpGuides, HelpPage } from '@floormesh/contracts'

import { http } from './http'

/** The guides the instance serves, then its decisions. */
export const fetchGuides = () => http.get<HelpGuides>('/api/help')

/** A guide by name (`views`, `adr/0074-the-interface-in-more-languages`). */
export const fetchGuide = (name: string) =>
  http.get<HelpPage>(`/api/help/${name.split('/').map(encodeURIComponent).join('/')}`)
