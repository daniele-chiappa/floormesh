import type { PeopleImport, PeoplePage, Person, PersonWrite } from '@floormesh/contracts'
import { getTagged, http, ifMatch, request, send } from './http'

/** The registry of people (ADR-0041): everything needs `people:manage`. */
const PEOPLE = '/api/people'

const one = (id: string) => `${PEOPLE}/${encodeURIComponent(id)}`

export interface PeopleQuery {
  q?: string
  active?: boolean | null
  department?: string | null
  limit?: number
  offset?: number
}

export function listPeople(query: PeopleQuery = {}): Promise<PeoplePage> {
  const params = new URLSearchParams()
  if (query.q) params.set('q', query.q)
  if (query.active != null) params.set('active', String(query.active))
  if (query.department) params.set('department', query.department)
  if (query.limit != null) params.set('limit', String(query.limit))
  if (query.offset) params.set('offset', String(query.offset))
  const search = params.toString()
  return http.get<PeoplePage>(search ? `${PEOPLE}?${search}` : PEOPLE)
}

export const fetchPerson = (id: string) => getTagged<Person>(one(id))

export const createPerson = (person: PersonWrite) => http.post<Person>(PEOPLE, person)

export const updatePerson = (id: string, person: PersonWrite, etag: string | null) =>
  request<Person>('PUT', one(id), person, ifMatch(etag))

export const deletePerson = (id: string, etag: string | null) =>
  request<void>('DELETE', one(id), undefined, ifMatch(etag))

/** A CSV file's people, upserted by external id; `dryRun`: what that would do. */
export function importPeople(
  file: Blob,
  options: { dryRun: boolean; deactivateMissing: boolean },
): Promise<PeopleImport> {
  const params = new URLSearchParams({
    dry_run: String(options.dryRun),
    deactivate_missing: String(options.deactivateMissing),
  })
  return send<PeopleImport>('POST', `${PEOPLE}/import?${params}`, file, {
    'content-type': 'text/csv',
  })
}

/** Where the registry downloads as CSV. */
export const EXPORT_URL = `${PEOPLE}/export`
