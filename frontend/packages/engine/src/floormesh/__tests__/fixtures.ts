import type { LiveEntity, LiveLink, ResolvedWidget } from '@floormesh/contracts'

export function widget(overrides: Partial<ResolvedWidget> = {}): ResolvedWidget {
  return {
    widget: 'agv-generic',
    states: [],
    events: [],
    parts: {},
    view2d: {
      icon: 'icon.svg',
      size: [1.2, 0.8],
      rotate: true,
      trail: 30,
      opacity: 1,
      badge: null,
      route: [],
      route_floors: [],
    },
    view3d: { model: null, rotation_offset: 0, fallback: null, bindings: {}, slots: null },
    templates: {},
    auto_open: null,
    actions: [],
    interaction: null,
    severity: null,
    ...overrides,
  }
}

export function entity(
  id: string,
  x: number,
  y: number,
  t: string,
  extra: Partial<LiveEntity> = {},
): LiveEntity {
  return {
    id,
    kind: 'agv',
    position: {
      x,
      y,
      z: 0,
      theta: 0,
      orientation: null,
      floor: 'A1',
      ts_source: t,
      ts_received: t,
    },
    status: 'moving',
    attributes: {},
    tags: [],
    widget: widget(),
    manual: false,
    metrics: {},
    alarm: null,
    presence: null,
    values: {},
    parent: null,
    ...extra,
  }
}

/** A cable from a switch's port to an access point. */
export const CABLE: LiveLink = {
  id: 'C-12',
  origin: 'link',
  kind: 'ethernet',
  status: 'installed',
  a: { id: 'SW1', port: 'Gi1/0/3', anchor: [2, 1, 1], floor: 'A1' },
  b: { id: 'AP-05', port: null, anchor: [18, 1, 3], floor: 'A1' },
  segments: [
    {
      floor: 'A1',
      points: [
        [2, 1, 1],
        [18, 1, 3],
      ],
      tray: null,
    },
  ],
  length: 16.137,
  widget: {
    widget: 'ethernet-cable',
    states: [],
    line: {} as never,
    templates: {},
    severity: null,
  },
  name: 'Patch 3-12',
  attributes: { category: '6A' },
}
