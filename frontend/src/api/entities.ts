/** Entities placed and moved by hand, through a view (ADR-0017), and their actions (ADR-0025). */

import type {
  ActionOutcome,
  EntityChange,
  EntityCreate,
  EntityMove,
  EntityMessage,
  EntityRack,
  MessageJournal,
  MessagePost,
  PlacedEntity,
  StopInfo,
  StopJournal,
} from '@floormesh/contracts'
import { http, ifMatch, request } from './http'

/** Request bodies: the server fills in what is left out. */
type CreateBody = Pick<EntityCreate, 'widget' | 'x' | 'y' | 'floor'> & Partial<EntityCreate>
type MoveBody = Pick<EntityMove, 'x' | 'y'> & Partial<EntityMove>
type ChangeBody = Partial<EntityChange>

const base = (view: string) => `/api/views/${encodeURIComponent(view)}/entities`
const one = (view: string, id: string) => `${base(view)}/${encodeURIComponent(id)}`

export const createEntity = (view: string, body: CreateBody) =>
  http.post<PlacedEntity>(base(view), body)

/** Moves go without `If-Match`: of two people moving the same thing, the last one wins. */
export const moveEntity = (view: string, id: string, body: MoveBody) =>
  http.post<PlacedEntity>(`${one(view, id)}/position`, body)

/** An entity's journal of messages, newest first; `before` the oldest one for older ones. */
export const fetchMessages = (view: string, id: string, limit = 20, before?: string) =>
  http.get<MessageJournal>(
    `${one(view, id)}/messages?limit=${limit}${before ? `&before=${encodeURIComponent(before)}` : ''}`,
  )

/** Say something about an entity (`entities:operate`). */
export const postMessage = (view: string, id: string, body: Partial<MessagePost>) =>
  http.post<EntityMessage>(`${one(view, id)}/messages`, body)

/** Put a device in a unit of a cabinet (the same or another): the server checks it fits. */
export const rackEntity = (view: string, id: string, body: EntityRack) =>
  http.post<PlacedEntity>(`${one(view, id)}/slot`, body)

export const changeEntity = (view: string, id: string, body: ChangeBody, revision?: number) =>
  request<PlacedEntity>('PATCH', one(view, id), body, ifMatch(revision?.toString()))

export const deleteEntity = (view: string, id: string) => http.delete<void>(one(view, id))

/** Run an action the entity's widget offers now, with its fields. */
export const runAction = (
  view: string,
  id: string,
  action: string,
  fields: Record<string, unknown> = {},
) => http.post<ActionOutcome>(`${one(view, id)}/actions/${encodeURIComponent(action)}`, { fields })

/** An entity's stops of the last day (its widget has `oee`, ADR-0055), the latest first. */
export const fetchStops = (view: string, id: string) =>
  http.get<StopJournal>(`${one(view, id)}/stops`)

/** Give a stop its reason (`entities:operate`): its time moves to it. */
export const giveReason = (view: string, id: string, stop: string, reason: string) =>
  request<StopInfo>('PUT', `${one(view, id)}/stops/${encodeURIComponent(stop)}`, { reason })
