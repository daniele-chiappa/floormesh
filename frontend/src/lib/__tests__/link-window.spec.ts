import { describe, expect, it } from 'vitest'

import { CABLE, entity } from '@floormesh/engine/fixtures'

import { linkView } from '../link-window'

describe("a link's window", () => {
  it('shows both ends, their ports and the state of the ports', () => {
    const switch1 = entity('SW1', 2, 1, '2026-10-02T10:00:00Z', {
      kind: 'switch',
      status: 'online',
      attributes: { name: 'Switch hall 1', ports: { 'Gi1/0/3': { status: 'down', speed: 1000 } } },
    })
    const view = linkView(CABLE, (id) => (id === 'SW1' ? switch1 : undefined))

    expect(view).toMatchObject({ name: 'Patch 3-12', length: 16.1, attributes: { category: '6A' } })
    expect(view.a).toEqual({
      side: 'A',
      id: 'SW1',
      label: 'Switch hall 1',
      kind: 'switch',
      status: 'online',
      port: 'Gi1/0/3',
      port_state: { status: 'down', speed: 1000 },
    })
    // An end the view does not hold now: its id, nothing else.
    expect(view.b).toEqual({
      side: 'B',
      id: 'AP-05',
      label: 'AP-05',
      kind: null,
      status: null,
      port: null,
      port_state: null,
    })
  })
})
