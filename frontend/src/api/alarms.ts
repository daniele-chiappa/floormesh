/** Alarms (ADR-0027): what people do with a view's alarms, and the rules. */

import type {
  AlarmDetail,
  AlarmOccurrence,
  AlarmRuleCheck,
  AlarmRuleInfo,
} from '@floormesh/contracts'
import { http, ifMatch, send } from './http'

const alarm = (view: string, id: string) =>
  `/api/views/${encodeURIComponent(view)}/alarms/${encodeURIComponent(id)}`

export const fetchAlarm = (view: string, id: string) => http.get<AlarmDetail>(alarm(view, id))

export const acknowledgeAlarm = (view: string, id: string, note?: string) =>
  http.post<AlarmOccurrence>(`${alarm(view, id)}/acknowledge`, { note: note || null })

export const shelveAlarm = (view: string, id: string, duration: string, note?: string) =>
  http.post<AlarmOccurrence>(`${alarm(view, id)}/shelve`, { duration, note: note || null })

export const unshelveAlarm = (view: string, id: string) =>
  http.post<AlarmOccurrence>(`${alarm(view, id)}/unshelve`, {})

export const silenceAlarm = (view: string, id: string, note?: string) =>
  http.post<AlarmOccurrence>(`${alarm(view, id)}/silence`, { note: note || null })

export const assignAlarm = (view: string, id: string, to: string | null) =>
  http.post<AlarmOccurrence>(`${alarm(view, id)}/assign`, { to })

export const commentAlarm = (view: string, id: string, note: string) =>
  http.post<AlarmDetail>(`${alarm(view, id)}/comments`, { note })

// --- rules --------------------------------------------------------------------------------

const RULES = '/api/alarm-rules'
const rule = (id: string) => `${RULES}/${encodeURIComponent(id)}`
const YAML = { 'content-type': 'application/yaml' }

export const fetchRules = () => http.get<AlarmRuleInfo[]>(RULES)

export const fetchRuleYaml = async (id: string): Promise<string> => {
  const response = await fetch(`${rule(id)}/yaml`, { credentials: 'same-origin' })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.text()
}

export const checkRule = (yaml: string) =>
  send<AlarmRuleCheck>('POST', `${RULES}/check`, yaml, YAML)

export const createRule = (yaml: string) => send<AlarmRuleInfo>('POST', RULES, yaml, YAML)

export const updateRule = (id: string, yaml: string, revision: number) =>
  send<AlarmRuleInfo>('PUT', rule(id), yaml, { ...YAML, ...ifMatch(String(revision)) })

export const deleteRule = (id: string) => http.delete<void>(rule(id))
