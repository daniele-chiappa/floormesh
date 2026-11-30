/**
 * What a link's window shows (iteration 11, DN1): the cable or relation, and its two
 * ends with their ports and the ports' state, as the link widgets' rules read them
 * (`a.port_state.status`). A link widget's `popup` template renders over the same.
 */
import type { LiveEntity, LiveLink, LiveLinkEnd } from '@floormesh/contracts'

export interface LinkEndView {
  side: 'A' | 'B'
  id: string
  label: string
  kind: string | null
  status: string | null
  port: string | null
  /** The port's attributes on its entity (`attributes.ports[port]`), if it has any. */
  port_state: Record<string, unknown> | null
}

export interface LinkView {
  id: string
  name: string | null
  kind: string
  origin: LiveLink['origin']
  status: string | null
  /** Metres, to the decimetre. */
  length: number
  attributes: Record<string, unknown>
  a: LinkEndView
  b: LinkEndView
}

function portState(entity: LiveEntity | undefined, port: string | null): LinkEndView['port_state'] {
  const ports = entity?.attributes.ports
  if (!port || !ports || typeof ports !== 'object' || Array.isArray(ports)) return null
  const state = (ports as Record<string, unknown>)[port]
  return state && typeof state === 'object' && !Array.isArray(state)
    ? (state as Record<string, unknown>)
    : null
}

function end(
  side: LinkEndView['side'],
  at: LiveLinkEnd,
  entityOf: (id: string) => LiveEntity | undefined,
): LinkEndView {
  const entity = entityOf(at.id)
  const name = entity?.attributes.name
  return {
    side,
    id: at.id,
    label: typeof name === 'string' && name ? name : at.id,
    kind: entity?.kind ?? null,
    status: entity?.status ?? null,
    port: at.port,
    port_state: portState(entity, at.port),
  }
}

export function linkView(
  link: LiveLink,
  entityOf: (id: string) => LiveEntity | undefined,
): LinkView {
  return {
    id: link.id,
    name: link.name,
    kind: link.kind,
    origin: link.origin,
    status: link.status,
    length: Math.round(link.length * 10) / 10,
    attributes: link.attributes as Record<string, unknown>,
    a: end('A', link.a, entityOf),
    b: end('B', link.b, entityOf),
  }
}
