/** An alarm as the server sends it, for tests. */
import type { AlarmOccurrence } from '@floormesh/contracts'

export function alarm(id: string, fields: Partial<AlarmOccurrence> = {}): AlarmOccurrence {
  return {
    id,
    rule: 'slow-bench',
    title: 'A slow bench',
    priority: 'high',
    subject: 'wb-1',
    subject_type: 'entity',
    active: true,
    acknowledged: false,
    raised_at: '2026-09-29T07:00:00Z',
    acknowledged_at: null,
    acknowledged_by: null,
    note: null,
    returned_at: null,
    closed_at: null,
    shelved_until: null,
    silenced_at: null,
    assigned_to: null,
    escalation: 0,
    escalated_at: null,
    message: null,
    data: {},
    ...fields,
  }
}
