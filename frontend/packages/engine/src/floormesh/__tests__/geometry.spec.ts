import { describe, expect, it } from 'vitest'

import { ViewState } from '../../core/camera'
import { angleDelta, lerpAngle, siteToWorld, worldToSite } from '../../core/coords'
import { globToRegExp, layerVisible } from '../layers'
import { pick } from '../../core/picking'
import { Trail } from '../../core/trails'

describe('coordinates', () => {
  it('maps the z-up site to the y-up world and back', () => {
    expect(siteToWorld(3, 4, 1)).toEqual([3, 1, -4])
    expect(worldToSite(3, 1, -4)).toEqual({ x: 3, y: 4, z: 1 })
  })

  it('interpolates angles the short way round', () => {
    expect(angleDelta(3, -3)).toBeCloseTo(2 * Math.PI - 6)
    expect(lerpAngle(Math.PI - 0.1, -Math.PI + 0.1, 0.5)).toBeCloseTo(Math.PI)
    expect(lerpAngle(0, Math.PI / 2, 0.5)).toBeCloseTo(Math.PI / 4)
  })
})

describe('layer selection', () => {
  it('matches like fnmatch, on the layer name or the kind', () => {
    expect(globToRegExp('zone:*').test('zone:danger')).toBe(true)
    expect(globToRegExp('rack?').test('racks')).toBe(true)
    expect(globToRegExp('[!a]nchors').test('anchors')).toBe(false)
    expect(globToRegExp('a.b').test('axb')).toBe(false)
    expect(layerVisible({ show: [], hide: ['anchors'] }, 'anchors', 'passthrough')).toBe(false)
    expect(layerVisible({ show: ['floor', 'zone:*'], hide: [] }, 'zone:danger', 'zone')).toBe(true)
    expect(layerVisible({ show: ['floor', 'wall'], hide: [] }, 'A-WALL', 'wall')).toBe(true)
    expect(layerVisible({ show: ['floor'], hide: [] }, 'RACKS', 'rack')).toBe(false)
    expect(layerVisible(null, 'anything', 'kind')).toBe(true)
  })
})

describe('view state', () => {
  const viewport = { width: 800, height: 400 }

  it('fits bounds and converts between screen and site', () => {
    const view = new ViewState()
    view.fit({ min: [0, 0], max: [60, 30] }, viewport, 0)

    expect(view.center).toEqual({ x: 30, y: 15 })
    expect(view.scale).toBeCloseTo(400 / 30)
    expect(view.siteToScreen(30, 15, viewport)).toEqual({ x: 400, y: 200 })
    const corner = view.screenToSite(0, 0, viewport)
    expect(corner.y).toBeCloseTo(30) // screen top is site north
  })

  it('turns the site on the screen, a point clicked staying the same site point', () => {
    const view = new ViewState()
    view.center = { x: 10, y: 20 }
    view.scale = 10
    view.rotation = Math.PI / 2 // north up, when north is the site's +x (north = -90°)

    // The site's +x is now up on the screen, its +y to the left.
    const ahead = view.siteToScreen(15, 20, viewport)
    const left = view.siteToScreen(10, 25, viewport)
    expect(ahead.x).toBeCloseTo(400)
    expect(ahead.y).toBeCloseTo(150)
    expect(left.x).toBeCloseTo(350)
    expect(left.y).toBeCloseTo(200)
    for (const [x, y] of [
      [3, 4],
      [10, 20],
      [-7.5, 31],
    ] as const) {
      const screen = view.siteToScreen(x, y, viewport)
      const back = view.screenToSite(screen.x, screen.y, viewport)
      expect(back.x).toBeCloseTo(x)
      expect(back.y).toBeCloseTo(y)
    }
    view.panBy(0, 50) // drag down: the content follows, the centre moves to what was above
    expect(view.center.x).toBeCloseTo(15)
    expect(view.center.y).toBeCloseTo(20)
  })

  it('fits turned bounds to the screen as they are turned', () => {
    const view = new ViewState()
    view.rotation = Math.PI / 2
    view.fit({ min: [0, 0], max: [30, 120] }, viewport, 0) // tall, turned: wide on the screen

    expect(view.scale).toBeCloseTo(800 / 120) // unturned, it would be 400 / 120
  })

  it('pans with the pointer and zooms around it', () => {
    const view = new ViewState()
    view.center = { x: 10, y: 10 }
    view.scale = 10
    view.panBy(50, 0) // drag right: the content follows, the centre moves west
    expect(view.center.x).toBeCloseTo(5)

    const before = view.screenToSite(600, 100, viewport)
    view.zoomAt(2, 600, 100, viewport)
    const after = view.screenToSite(600, 100, viewport)
    expect(view.scale).toBe(20)
    expect(after.x).toBeCloseTo(before.x)
    expect(after.y).toBeCloseTo(before.y)
  })
})

describe('picking', () => {
  const agv = { id: 'agv', x: 10, y: 10, theta: Math.PI / 2, length: 2, width: 1 }

  it('finds the entity whose turned footprint holds the point', () => {
    expect(pick([agv], 10, 10.9)).toBe('agv') // along the heading (north)
    expect(pick([agv], 10.9, 10)).toBeNull() // across it: only 0.5 m
    expect(pick([agv], 10.6, 10, 0.2)).toBe('agv') // within the tolerance
  })

  it('prefers the closest centre', () => {
    const other = { ...agv, id: 'other', x: 10, y: 11 }
    expect(pick([agv, other], 10, 10.8)).toBe('other')
  })
})

describe('trails', () => {
  it('keeps the recent path, skipping tiny moves', () => {
    const trail = new Trail()
    trail.record(0, 0, 0, 2)
    trail.record(100, 0.01, 0, 2) // under MIN_STEP
    trail.record(1000, 1, 0, 2)
    trail.record(3000, 2, 0, 2)

    expect(trail.points().map((p) => p.x)).toEqual([1, 2])
    trail.record(3100, 3, 0, 0)
    expect(trail.points()).toEqual([])
    expect(trail.length).toBe(0)
  })

  it('keeps each point’s floor and height, a point on another floor always', () => {
    const trail = new Trail()
    trail.record(0, 2, 2, 60, 0, 'A2')
    trail.record(100, 3, 2, 60, -0.6, 'A2') // down the stairs
    trail.record(200, 3, 2, 60, 0, 'A1') // off them, a floor down: kept, though in place
    trail.record(300, 3, 2, 60, 0.02, 'A1') // under MIN_STEP

    expect(trail.points().map(({ x, z, floor }) => [x, z, floor])).toEqual([
      [2, 0, 'A2'],
      [3, -0.6, 'A2'],
      [3, 0, 'A1'],
    ])
    expect(trail.floorAt(trail.start + 2)).toBe('A1')
  })

  it('keeps its points in order while they move to the front and the room grows', () => {
    const trail = new Trail()
    // 1 m a second for 100 s, 10 s kept: the arrays fill up, move and grow.
    for (let i = 0; i <= 1000; i++) trail.record(i * 100, i * 0.1, 0, 10)
    expect(trail.length).toBe(101)
    const xs = trail.points().map((p) => Math.round(p.x * 10) / 10)
    expect(xs[0]).toBe(90)
    expect(xs[xs.length - 1]).toBe(100)
    expect(xs.every((x, i) => i === 0 || x > xs[i - 1]!)).toBe(true)
    for (let i = 1001; i <= 1500; i++) trail.record(i * 100, i * 0.1, 0, 60)
    expect(trail.length).toBe(601) // 50 s more, and the 10 s from before still in the minute
    expect(trail.xs.length).toBeGreaterThanOrEqual(601)
  })
})
