import * as THREE from 'three/webgpu'
import { describe, expect, it } from 'vitest'

import type { LiveLink, ResolvedLine } from '@floormesh/contracts'

import {
  dashes,
  distanceToPolyline,
  drawnRoutes,
  effectOpacity,
  FAN_M,
  fanOut,
  LinkLayer,
  LinkModel,
  midpoint,
  ribbon,
  routeOf,
  traceFrom,
  type LinkFrame,
  type Vec3,
} from '../links'

const LINE: ResolvedLine = {
  color: '#378add',
  width: 1,
  unit: 'px',
  dash: [4, 3],
  casing: null,
  opacity: 1,
  arrows: 'none',
  flow: 0,
  effect: 'none',
}

function link(
  id: string,
  line: Partial<ResolvedLine> = {},
  points = [
    [3, 4, 0],
    [10, 4, 3],
  ],
): LiveLink {
  const at = (p: number[]) => [p[0]!, p[1]!, p[2]!] as [number, number, number]
  return {
    id,
    origin: 'relation',
    kind: 'ap',
    status: null,
    a: { id: 'agv-01', port: null, anchor: at(points[0]!), floor: 'A1' },
    b: { id: 'AP-05', port: null, anchor: at(points[points.length - 1]!), floor: 'A1' },
    segments: [
      { floor: 'A1', points: points.map(at) as LiveLink['segments'][number]['points'], tray: null },
    ],
    length: 7.6,
    widget: {
      widget: 'wifi-association',
      states: [],
      line: { ...LINE, ...line },
      templates: {},
      severity: null,
    },
    name: null,
    attributes: {},
  }
}

function frame(ends: Record<string, { x: number; y: number }> = {}, scale = 10): LinkFrame {
  return {
    mode: '2d',
    ends: (id) => (ends[id] ? { ...ends[id], floor: 'A1' } : undefined),
    shown: (floor) => floor === 'A1',
    base: () => 0,
    pixelsPerMetre: scale,
    time: 0,
  }
}

describe('links', () => {
  it('are kept as the WebSocket sends them', () => {
    const model = new LinkModel()
    model.applySnapshot({ links: [link('a'), link('b')] })
    model.applyDelta({ links: [link('c')] })
    model.applyRemoved({ links: ['a'] })
    expect([...model.links.keys()]).toEqual(['b', 'c'])
    model.applySnapshot({}) // a snapshot without links (an older server) keeps them
    expect(model.links.size).toBe(2)
    model.applySnapshot({ links: [] })
    expect(model.links.size).toBe(0)
  })

  it('run from where their ends are drawn now, through the server waypoints', () => {
    const cable = link('c', {}, [
      [0, 0, 0],
      [5, 0, 2.8],
      [5, 8, 2.8],
      [9, 8, 0],
    ])
    const [route] = routeOf(cable, (id) =>
      id === 'agv-01' ? { x: 0.5, y: 0.2, floor: 'A1' } : undefined,
    )
    expect(route!.points).toEqual([
      [0.5, 0.2, 0], // moved to the drawn end, keeping the anchor's height
      [5, 0, 2.8],
      [5, 8, 2.8],
      [9, 8, 0], // not drawn: the server's anchor
    ])
    const other = routeOf(cable, () => ({ x: 1, y: 1, floor: 'A2' }))[0]!
    expect(other.points[0]).toEqual([0, 0, 0]) // an end on another floor does not move it
  })

  it('are picked near their route, and labelled halfway', () => {
    const square = [
      [0, 0],
      [10, 0],
      [10, 10],
    ]
    expect(distanceToPolyline(5, 1, square)).toBeCloseTo(1)
    expect(distanceToPolyline(12, 5, square)).toBeCloseTo(2)
    expect(distanceToPolyline(-3, -4, square)).toBeCloseTo(5)
    const middle = midpoint([
      {
        floor: 'A1',
        points: [
          [0, 0, 0],
          [10, 0, 0],
          [10, 10, 0],
        ],
      },
    ])
    expect(middle).toEqual({ floor: 'A1', point: [10, 0, 0] })
  })

  it('keep dashes in pixels the same on the screen, and blink or pulse', () => {
    const pattern = dashes(LINE, 20)! // 4 and 3 px at 20 px/m
    expect(pattern.dash).toBeCloseTo(0.2)
    expect(pattern.gap).toBeCloseTo(0.15)
    expect(dashes({ ...LINE, unit: 'm', dash: [1] }, 20)).toEqual({ dash: 1, gap: 1 })
    expect(dashes({ ...LINE, dash: [] }, 20)).toBeNull()
    expect(effectOpacity(LINE, 0)).toBe(1)
    expect(effectOpacity({ ...LINE, effect: 'blink' }, 250)).toBe(1)
    expect(effectOpacity({ ...LINE, effect: 'blink' }, 750)).toBeCloseTo(0.15)
    expect(effectOpacity({ ...LINE, effect: 'pulse', opacity: 0.8 }, 0)).toBeCloseTo(0.8)
    expect(effectOpacity({ ...LINE, effect: 'pulse' }, 500)).toBeCloseTo(0.1)
  })
})

describe('the link layer', () => {
  it('draws thin lines, and wide ones and casings as ribbons, all translucent', () => {
    const model = new LinkModel()
    model.applySnapshot({
      links: [
        link('thin', { opacity: 0.5 }),
        link('wide', { width: 3, casing: '#000000', dash: [] }),
      ],
    })
    const layer = new LinkLayer()
    layer.update(model, frame())

    const thin = layer.group.children.find((o) => (o.userData as { link?: string }).link === 'thin')
    expect(thin).toBeInstanceOf(THREE.Line)
    const material = (thin as THREE.Line).material as THREE.LineDashedNodeMaterial
    expect(material.opacity).toBe(0.5)
    expect(material.dashSize).toBeCloseTo(0.4) // 4 and 3 px at 10 px/m
    expect(material.gapSize).toBeCloseTo(0.3)
    const ribbons = layer.group.children.filter((o) => o instanceof THREE.Mesh) as THREE.Mesh[]
    expect(ribbons).toHaveLength(2) // the wide line and its casing
    expect(ribbons.map((r) => r.geometry.getAttribute('position').count)).toEqual([6, 6])
    expect(layer.group.children).toHaveLength(3)
  })

  it('moves the same objects when an end moves, and drops what the server removed', () => {
    const model = new LinkModel()
    model.applySnapshot({ links: [link('ap')] })
    const layer = new LinkLayer()
    layer.update(model, frame())
    const [object] = layer.group.children as THREE.Line[]
    layer.update(model, frame({ 'agv-01': { x: 4, y: 4 } }))

    expect(layer.group.children).toEqual([object])
    const position = object!.geometry.getAttribute('position')
    expect([position.getX(0), position.getZ(0)]).toEqual([4, -4]) // site y is world -z
    expect(layer.routes().get('ap')![0]!.points[0]).toEqual([4, 4, 0])
    expect(layer.linkAt(2.5, 0, (p) => ({ x: p[0] * 10, y: p[1] * 10 }))).toBeNull()
    expect(layer.linkAt(60, 40, (p) => ({ x: p[0] * 10, y: p[1] * 10 }))).toBe('ap')

    model.applyRemoved({ links: ['ap'] })
    layer.update(model, frame())
    expect(layer.group.children).toEqual([])
  })
})

describe('cables in trays, fans, traces', () => {
  const cable = (id: string, a: string, b: string, trayed = false): LiveLink => {
    const base = link(id, {}, [
      [2, 1, 0],
      [2, 5, 3],
      [18, 5, 3],
      [18, 1, 0],
    ])
    return {
      ...base,
      origin: 'link',
      kind: 'ethernet',
      a: { ...base.a, id: a },
      b: { ...base.b, id: b },
      segments: trayed
        ? [
            {
              floor: 'A1',
              points: [
                [2, 1, 0],
                [2, 5, 3],
              ],
              tray: null,
            },
            {
              floor: 'A1',
              points: [
                [2, 5, 3],
                [18, 5, 3],
              ],
              tray: 'T1',
            },
            {
              floor: 'A1',
              points: [
                [18, 5, 3],
                [18, 1, 0],
              ],
              tray: null,
            },
          ]
        : base.segments,
    }
  }

  it('hide what runs in a tray until the cable is revealed', () => {
    const model = new LinkModel()
    model.applySnapshot({ links: [cable('c', 'SW-1', 'AP-1', true)] })
    const layer = new LinkLayer()
    layer.update(model, frame())
    expect(
      layer
        .routes()
        .get('c')!
        .map((r) => r.tray),
    ).toEqual([null, null])
    layer.update(model, { ...frame(), revealed: new Set(['c']) })
    expect(
      layer
        .routes()
        .get('c')!
        .map((r) => r.tray),
    ).toEqual([null, 'T1', null])
  })

  it('fan out the cables that leave one point, across their first leg', () => {
    const routes = new Map([
      [
        'b',
        [
          {
            floor: 'A1',
            points: [
              [0, 0, 0],
              [10, 0, 0],
            ] as Vec3[],
          },
        ],
      ],
      [
        'a',
        [
          {
            floor: 'A1',
            points: [
              [0, 0, 0],
              [10, 0, 0],
            ] as Vec3[],
          },
        ],
      ],
      [
        'alone',
        [
          {
            floor: 'A1',
            points: [
              [5, 5, 0],
              [9, 9, 0],
            ] as Vec3[],
          },
        ],
      ],
    ])
    fanOut(routes)
    expect(routes.get('a')![0]!.points[0]).toEqual([0, -FAN_M / 2, 0])
    expect(routes.get('b')![0]!.points[0]).toEqual([0, FAN_M / 2, 0])
    expect(routes.get('alone')![0]!.points[0]).toEqual([5, 5, 0])
  })

  it('trace from an AGV to its access point, the cable, the switch and its uplink', () => {
    const links: LiveLink[] = [
      {
        ...link('ap:agv-01:AP-1'),
        a: { ...link('x').a, id: 'agv-01' },
        b: { ...link('x').b, id: 'AP-1' },
      },
      {
        ...link('ap_candidates:agv-01:AP-2'),
        kind: 'ap_candidates',
        a: { ...link('x').a, id: 'agv-01' },
        b: { ...link('x').b, id: 'AP-2' },
      },
      cable('sw1-ap1', 'SW-1', 'AP-1'),
      cable('sw2-ap2', 'SW-2', 'AP-2'),
      cable('uplink', 'SW-1', 'SW-9'),
      cable('sw1-ap3', 'SW-1', 'AP-3'), // another access point: not the way up
      cable('sw9-ap9', 'SW-9', 'AP-9'),
      cable('elsewhere', 'SW-7', 'AP-7'),
    ]
    const containment = {
      parent: (id: string) => ({ 'SW-1': 'CAB-A', 'SW-9': 'CAB-B' })[id] ?? null,
      children: (id: string) => ({ 'CAB-A': ['SW-1'], 'CAB-B': ['SW-9'] })[id] ?? [],
    }
    expect([...traceFrom('agv-01', links, containment, 'ap')].sort()).toEqual([
      'ap:agv-01:AP-1',
      'ap_candidates:agv-01:AP-2', // drawn, but the trace goes on from the access point only
      'sw1-ap1',
      'uplink',
    ])
    // From the cabinet: every cable of its switch, then the uplink on.
    expect([...traceFrom('CAB-A', links, containment, null)].sort()).toEqual([
      'sw1-ap1',
      'sw1-ap3',
      'uplink',
    ])
  })

  it('draw arrows and make the dashes flow', () => {
    const model = new LinkModel()
    model.applySnapshot({ links: [link('flow', { arrows: 'b', flow: 20, dash: [] })] })
    const layer = new LinkLayer()
    layer.update(model, { ...frame(), time: 1000 })
    const [line, arrow] = layer.group.children as THREE.Line[]
    expect((arrow!.userData as { arrow?: boolean }).arrow).toBe(true)
    const material = line!.material as THREE.LineDashedNodeMaterial
    expect(material.dashSize).toBeCloseTo(0.6) // flowing lines get dashes: 6 px at 10 px/m
    expect(material.dashOffset).toBeCloseTo(-2) // 20 px/s, 1 s, 10 px/m
  })
})

describe('a riser in 2D', () => {
  it('is a point: wide lines skip the leg of no length', () => {
    const model = new LinkModel()
    model.applySnapshot({
      links: [
        link('riser', { width: 3, dash: [] }, [
          [2, 1, 0],
          [2, 1, 3],
          [2, 5, 3],
        ]),
      ],
    })
    const layer = new LinkLayer()
    layer.update(model, frame())
    const [wide] = layer.group.children as THREE.Mesh[]
    // One quad: up the riser is nothing seen from above (no joint either: a single leg).
    expect(wide!.geometry.getAttribute('position').count).toBe(6)
  })
})

describe('a riser between floors', () => {
  // A cable from A1 up to A2 (4 m above, 7 m when the floors are pulled apart).
  const routes = [
    {
      floor: 'A1',
      points: [
        [0, 0, 0],
        [5, 0, 2.5],
      ] as Vec3[],
      tray: null,
    },
    {
      floor: 'A2',
      points: [
        [5, 0, 0.5],
        [9, 3, 0.5],
      ] as Vec3[],
      tray: null,
    },
  ]
  const stack = (mode: '2d' | '3d', shown: string[], bases: Record<string, number>) => ({
    mode,
    shown: (floor: string) => shown.includes(floor),
    base: (floor: string) => bases[floor] ?? 0,
  })

  it('joins the floors in 3D, from where the cable leaves to where it arrives', () => {
    const drawn = drawnRoutes(routes, stack('3d', ['A1', 'A2'], { A1: 0, A2: 7 }), false)
    expect(drawn.map((r) => r.floor)).toEqual(['A1', 'A1', 'A2'])
    expect(drawn[1]!.points).toEqual([
      [5, 0, 2.5],
      [5, 0, 7.5], // measured from A1: the level of A2, and the height above it
    ])
  })

  it('is not drawn to a floor hidden, nor in 2D', () => {
    expect(drawnRoutes(routes, stack('3d', ['A1'], { A2: 4 }), false)).toEqual([routes[0]])
    expect(drawnRoutes(routes, stack('2d', ['A1', 'A2'], {}), false)).toEqual(routes)
  })

  it('is a line of the cable, in the world at both floors', () => {
    const model = new LinkModel()
    const base = link('up')
    model.applySnapshot({
      links: [{ ...base, segments: routes as LiveLink['segments'], b: { ...base.b, floor: 'A2' } }],
    })
    const layer = new LinkLayer()
    layer.update(model, {
      ...frame(),
      mode: '3d',
      shown: () => true,
      base: (floor) => (floor === 'A2' ? 4 : 0),
    })
    const lines = layer.group.children as THREE.Line[]
    expect(lines).toHaveLength(3)
    const riser = lines[1]!.geometry.getAttribute('position')
    expect([riser.getY(0), riser.getY(1)]).toEqual([2.5, 4.5]) // world y is up
    expect(layer.routes().get('up')).toHaveLength(3) // picked too
  })
})

describe('ribbons', () => {
  it('are quads along the legs, squares at the joints, or dashes only', () => {
    const points = [
      [0, 0, 0],
      [10, 0, 0],
      [10, 0, -10],
    ]
    expect(ribbon(points, 1).length / 3).toBe(3 * 6) // two legs, one joint
    const dashed = ribbon(points.slice(0, 2), 1, { dash: 1, gap: 1, offset: 0 })
    expect(dashed.length / 3).toBe(5 * 6) // five dashes along 10 m
    const shifted = ribbon(points.slice(0, 2), 1, { dash: 1, gap: 1, offset: 0.5 })
    expect(shifted[6]).toBeCloseTo(0.5) // shifted by half a dash: the first one ends at 0.5 m
    const [x0, , z0, x1, , z1] = ribbon(
      [
        [0, 0, 0],
        [0, 3, 0],
      ],
      0.4,
    )
    expect(Math.hypot(x1! - x0!, z1! - z0!)).toBeCloseTo(0.4) // a riser still has a width
  })
})
