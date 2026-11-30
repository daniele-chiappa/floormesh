/**
 * Where to start a connector that maps messages: a definition that works, and a message it
 * maps, for the form to fill in and try before anything is saved (iteration 27). Ids, the
 * topic, the floor and the JSON paths are the example's: each is changed to the device's.
 */
export interface ConnectorExample {
  /** The connector's id, when none is written yet. */
  id: string
  config: Record<string, unknown>
  /** The sample's topic (MQTT) or path after `/push/` (webhook-in). */
  topic: string
  payload: string
}

const MAPPING = {
  id: 'badge-{badge}',
  kind: 'person',
  position: { x: '$.x', y: '$.y', floor: 'A1' },
  status: '$.status',
}

const PAYLOAD = '{\n  "x": 12.5,\n  "y": 4.0,\n  "status": "idle"\n}'

export const CONNECTOR_EXAMPLES: Readonly<Record<string, ConnectorExample>> = {
  'mqtt-generic': {
    id: 'badges',
    config: { subscriptions: [{ topic: 'site/{zone}/badge/{badge}', mapping: MAPPING }] },
    topic: 'site/north/badge/B7',
    payload: PAYLOAD,
  },
  'webhook-in': {
    id: 'mes-badges',
    config: { accounts: ['token-mes'], routes: [{ path: 'badges/{badge}', mapping: MAPPING }] },
    topic: 'badges/B7',
    payload: PAYLOAD,
  },
}

/** A fresh copy of a type's example, if it has one. */
export function exampleOf(type: string | undefined): ConnectorExample | null {
  const found = type ? CONNECTOR_EXAMPLES[type] : undefined
  return found ? structuredClone(found) : null
}
