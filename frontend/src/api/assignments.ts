import type {
  AssignablePeople,
  Assignment,
  AssignmentList,
  AssignmentWrite,
  ViewShifts,
} from '@floormesh/contracts'
import { http, ifMatch, request } from './http'

/** Assignments in a view (ADR-0041): `assignments:edit` writes, planners read. */
const base = (view: string) => `/api/views/${encodeURIComponent(view)}/assignments`

export function listAssignments(view: string, from: string, to: string): Promise<AssignmentList> {
  const params = new URLSearchParams({ from, to })
  return http.get<AssignmentList>(`${base(view)}?${params}`)
}

export const createAssignment = (view: string, write: AssignmentWrite) =>
  http.post<Assignment>(base(view), write)

export const endAssignment = (view: string, assignment: Assignment) =>
  request<void>(
    'DELETE',
    `${base(view)}/${encodeURIComponent(assignment.id)}`,
    undefined,
    ifMatch(String(assignment.revision)),
  )

export function assignablePeople(view: string, q = ''): Promise<AssignablePeople> {
  const params = new URLSearchParams({ q, limit: '200' })
  return http.get<AssignablePeople>(`${base(view)}/people?${params}`)
}

/** The shifts of the view's places on a day (`YYYY-MM-DD`). */
export const viewShifts = (view: string, day: string) =>
  http.get<ViewShifts>(`${base(view)}/shifts?${new URLSearchParams({ date: day })}`)

/** What a person dragged from the Assignments panel carries: all but the target. */
export const DRAGGED_ASSIGNMENT = 'application/x-floormesh-assignment'

export interface DraggedAssignment {
  write: Omit<AssignmentWrite, 'target'>
  /** Who, and when, for the message once assigned. */
  name: string
  when: string
}

/** An assignment of the person to a target, from what was dragged. */
export const withTarget = (
  dragged: DraggedAssignment,
  target: AssignmentWrite['target'],
): AssignmentWrite => ({ ...dragged.write, target })
