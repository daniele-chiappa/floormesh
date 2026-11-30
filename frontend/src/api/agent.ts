import type { AgentStatus } from '@floormesh/contracts'

import { http } from './http'

/** Whether the map editor's agent is on, its limits, and your conversations on the map. */
export const fetchAgentStatus = (slug: string) =>
  http.get<AgentStatus>(`/api/maps/${encodeURIComponent(slug)}/agent`)

/** Whether the agent is on in a live view, and the person's conversations there (ADR-0072). */
export const fetchViewAgentStatus = (slug: string) =>
  http.get<AgentStatus>(`/api/views/${encodeURIComponent(slug)}/agent`)
