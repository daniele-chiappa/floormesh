import type {
  IdentitySourceInfo,
  ResourceRef,
  TeamCreate,
  TeamInfo,
  TeamUpdate,
  UserCreate,
  UserInfo,
  UserUpdate,
} from '@floormesh/contracts'
import { http } from './http'

/** Users and teams (ADR-0007): instance administrators only. */
const id = encodeURIComponent

export const listUsers = () => http.get<UserInfo[]>('/api/users')
export const createUser = (body: UserCreate) => http.post<UserInfo>('/api/users', body)
export const updateUser = (userId: string, body: UserUpdate) =>
  http.patch<UserInfo>(`/api/users/${id(userId)}`, body)
/** Set by an administrator for someone else, it must be changed at the next sign-in. */
export const resetPassword = (userId: string, password: string) =>
  http.put<void>(`/api/users/${id(userId)}/password`, { password })

export const listTeams = () => http.get<TeamInfo[]>('/api/teams')
export const createTeam = (body: TeamCreate) => http.post<TeamInfo>('/api/teams', body)
export const updateTeam = (teamId: string, body: TeamUpdate) =>
  http.patch<TeamInfo>(`/api/teams/${id(teamId)}`, body)
export const deleteTeam = (teamId: string) => http.delete<void>(`/api/teams/${id(teamId)}`)
export const addMember = (teamId: string, userId: string) =>
  http.put<TeamInfo>(`/api/teams/${id(teamId)}/members/${id(userId)}`)
export const removeMember = (teamId: string, userId: string) =>
  http.delete<TeamInfo>(`/api/teams/${id(teamId)}/members/${id(userId)}`)
export const addResource = (teamId: string, resource: ResourceRef) =>
  http.put<TeamInfo>(`/api/teams/${id(teamId)}/resources/${resource.type}/${id(resource.id)}`)
export const removeResource = (teamId: string, resource: ResourceRef) =>
  http.delete<TeamInfo>(`/api/teams/${id(teamId)}/resources/${resource.type}/${id(resource.id)}`)

/** Identity providers and token issuers, with the teams their groups make: read-only. */
export const listIdentitySources = () => http.get<IdentitySourceInfo[]>('/api/identity-sources')
