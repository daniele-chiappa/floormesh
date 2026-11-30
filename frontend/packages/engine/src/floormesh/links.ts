/**
 * Links between entities (ADR-0021): cables and relations, as the server sends
 * them (`LiveLink`, with its resolved line), drawn between where their ends
 * are drawn now. The server's route gives the waypoints; every frame, the first
 * and last points move to the interpolated positions of the two ends, so a line
 * follows an AGV smoothly between messages.
 *
 * Thin lines (up to 1.5 px) are `THREE.Line`s; wider ones, and casings, are
 * ribbons of triangles (`ribbon`), in pixels or metres: `Line2` does not draw
 * on the WebGL2 fallback. Both can be translucent. Dashes in pixels keep their
 * length on the screen at any zoom.
 *
 * Parts of a cable inside a tray (`LinkSegment.tray`) are hidden, as the tray
 * hides them on site, until the cable is selected or traced from a selected
 * entity (`traceFrom`); then the whole route is drawn, emphasized. Cables that
 * leave the same point (the ports of a switch in its cabinet) fan out.
 */

import * as THREE from 'three/webgpu'

import type { LiveLink, ResolvedLine, WsDelta, WsRemoved, WsSnapshot } from '@floormesh/contracts'

import { siteToWorld } from '../core/coords'
import { ENTITY_ORDER } from '../core/order'

export type Vec3 = [number, number, number]

/** Where an end is drawn now (site metres), if it is. */
export interface EndPose {
  x: number
  y: number
  floor: string
}

/** A link's route on one floor, in site metres (`z` above the floor). */
export interface Route {
  floor: string
  points: Vec3[]
  /** The tray this part runs in: drawn only while the link is revealed. */
  tray?: string | null
}

/** Lines at most this wide (px) are drawn as plain lines, which can be translucent. */
const THIN_PX = 1.5
/** A link this close to the pointer (px) is under it. */
export const LINK_PICK_PX = 5
/** Links lie just above the floor in 2D (metres), under trails and entities. */
const LIFT_2D = 0.004
/** Metres between the cables that leave one point (the ports of a switch). */
export const FAN_M = 0.2
/** How far a trace goes through cables, from the entity selected. */
const TRACE_DEPTH = 8
/** The size of arrowheads, pixels. */
const ARROW_PX = 9

/** The links a client knows, from the WebSocket's `links` fields. */
export class LinkModel {
  readonly links = new Map<string, LiveLink>()

  /** Replace every link; a snapshot without `links` (an older server, a test) keeps them. */
  applySnapshot(message: Partial<Pick<WsSnapshot, 'links'>>): void {
    if (!message.links) return
    this.links.clear()
    for (const link of message.links) this.links.set(link.id, link)
  }

  applyDelta(message: Partial<Pick<WsDelta, 'links'>>): void {
    for (const link of message.links ?? []) this.links.set(link.id, link)
  }

  applyRemoved(message: Partial<Pick<WsRemoved, 'links'>>): void {
    for (const id of message.links ?? []) this.links.delete(id)
  }
}

/**
 * A link's route now: the server's segments, with the first point moved to
 * where end `a` is drawn and the last one to where `b` is (on their floors).
 * An end that is not drawn keeps the server's anchor.
 */
export function routeOf(link: LiveLink, ends: (id: string) => EndPose | undefined): Route[] {
  const routes: Route[] = link.segments.map((s) => ({
    floor: s.floor,
    points: s.points.map((p) => [p[0], p[1], p[2]] as Vec3),
    tray: s.tray ?? null,
  }))
  const first = routes[0]
  const last = routes[routes.length - 1]
  const a = ends(link.a.id)
  const b = ends(link.b.id)
  if (first && a && a.floor === first.floor) {
    first.points[0] = [a.x, a.y, first.points[0]![2]]
  }
  if (last && b && b.floor === last.floor) {
    const end = last.points.length - 1
    last.points[end] = [b.x, b.y, last.points[end]![2]]
  }
  return routes
}

/**
 * Spread the ends of links that leave one point, across their first leg,
 * `FAN_M` apart (in id order), so that each can be told apart and picked.
 */
export function fanOut(routes: ReadonlyMap<string, Route[]>): void {
  type End = { route: Route; index: number; next: Vec3 }
  const groups = new Map<string, End[]>()
  for (const [, parts] of [...routes].sort(([a], [b]) => a.localeCompare(b))) {
    const first = parts[0]
    const last = parts[parts.length - 1]
    const ends: End[] = []
    if (first && first.points.length > 1)
      ends.push({ route: first, index: 0, next: first.points[1]! })
    if (last && last.points.length > 1) {
      const n = last.points.length
      ends.push({ route: last, index: n - 1, next: last.points[n - 2]! })
    }
    for (const end of ends) {
      const [x, y] = end.route.points[end.index]!
      const key = `${end.route.floor}|${x.toFixed(2)},${y.toFixed(2)}`
      groups.set(key, [...(groups.get(key) ?? []), end])
    }
  }
  for (const group of groups.values()) {
    if (group.length < 2) continue
    group.forEach(({ route, index, next }, i) => {
      const [x, y, z] = route.points[index]!
      // Across the leg that leaves the point: a vertical riser has none, look further.
      let [dx, dy] = [next[0] - x, next[1] - y]
      if (Math.hypot(dx, dy) < 1e-6) {
        const far =
          route.points[index === 0 ? Math.min(2, route.points.length - 1) : Math.max(0, index - 2)]!
        ;[dx, dy] = [far[0] - x, far[1] - y]
      }
      const length = Math.hypot(dx, dy) || 1
      const offset = (i - (group.length - 1) / 2) * FAN_M
      route.points[index] = [x + (-dy / length) * offset, y + (dx / length) * offset, z]
    })
  }
}

/** Who is where in containers, for traces: an entity's parent and children. */
export interface Containment {
  parent(id: string): string | null
  children(id: string): readonly string[]
}

/**
 * The links to show when an entity is selected: from it (and what it contains)
 * its relations, then the cables from it and from the targets of its first
 * relation (the access point an AGV uses), onwards through switches and their
 * containers: AGV → access point → cable → switch → uplink. Past the first
 * cable, the trace only goes on to what sits in containers (switches in their
 * cabinets), not to other access points: the way up, not the whole network.
 */
export function traceFrom(
  start: string,
  links: Iterable<LiveLink>,
  containment: Containment,
  primaryRelation: string | null,
): Set<string> {
  const all = [...links]
  const traced = new Set<string>()
  const around = (id: string) => [id, ...containment.children(id)]
  let frontier = new Set(around(start))
  const seen = new Set(frontier)
  for (const link of all) {
    if (link.origin !== 'relation' || !frontier.has(link.a.id)) continue
    traced.add(link.id)
    if (link.kind === primaryRelation && !seen.has(link.b.id)) {
      frontier.add(link.b.id)
      seen.add(link.b.id)
    }
  }
  for (let depth = 0; depth < TRACE_DEPTH && frontier.size; depth++) {
    const next = new Set<string>()
    for (const link of all) {
      if (link.origin !== 'link' || traced.has(link.id)) continue
      const [a, b] = [link.a.id, link.b.id]
      if (!frontier.has(a) && !frontier.has(b)) continue
      const far = frontier.has(a) ? b : a
      const infrastructure =
        containment.parent(far) !== null || containment.children(far).length > 0
      if (depth > 0 && !infrastructure && !seen.has(far)) continue // another access point
      traced.add(link.id)
      for (const end of [a, b]) {
        const parent = containment.parent(end)
        for (const id of [end, ...(parent ? around(parent) : [])]) {
          if (!seen.has(id)) {
            seen.add(id)
            next.add(id)
          }
        }
      }
    }
    frontier = next
  }
  return traced
}

/** The distance from a point to a polyline, in the plane. */
export function distanceToPolyline(
  x: number,
  y: number,
  points: readonly (readonly number[])[],
): number {
  let best = Infinity
  for (let i = 1; i < points.length; i++) {
    const [ax, ay] = points[i - 1] as [number, number]
    const [bx, by] = points[i] as [number, number]
    const dx = bx - ax
    const dy = by - ay
    const length2 = dx * dx + dy * dy
    const t = length2 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / length2)) : 0
    best = Math.min(best, Math.hypot(x - (ax + t * dx), y - (ay + t * dy)))
  }
  return best
}

/** Halfway along the routes (in 3D), where a link's label stands. */
export function midpoint(routes: readonly Route[]): { floor: string; point: Vec3 } | null {
  const legs: { floor: string; a: Vec3; b: Vec3; length: number }[] = []
  for (const route of routes) {
    for (let i = 1; i < route.points.length; i++) {
      const a = route.points[i - 1]!
      const b = route.points[i]!
      legs.push({
        floor: route.floor,
        a,
        b,
        length: Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]),
      })
    }
  }
  const total = legs.reduce((sum, leg) => sum + leg.length, 0)
  let left = total / 2
  for (const leg of legs) {
    if (left <= leg.length || leg === legs[legs.length - 1]) {
      const t = leg.length ? Math.min(1, left / leg.length) : 0
      const point = leg.a.map((v, i) => v + (leg.b[i]! - v) * t) as Vec3
      return { floor: leg.floor, point }
    }
    left -= leg.length
  }
  return null
}

/**
 * A line's dash and gap in metres, now: dashes in pixels scale with the zoom
 * (`pixelsPerMetre`). Only the first pair of the pattern is drawn. `null`: solid.
 */
export function dashes(
  line: ResolvedLine,
  pixelsPerMetre: number,
): { dash: number; gap: number } | null {
  const [dash, gap = dash] = line.dash
  if (dash === undefined || gap === undefined) return null
  const scale = line.unit === 'px' ? 1 / Math.max(pixelsPerMetre, 1e-6) : 1
  return { dash: dash * scale, gap: gap * scale }
}

/** How opaque a line is at `time` (ms), with its effect: blinking or pulsing. */
export function effectOpacity(line: ResolvedLine, time: number): number {
  switch (line.effect) {
    case 'blink':
      return Math.floor(time / 500) % 2 === 0 ? line.opacity : line.opacity * 0.15
    case 'pulse':
      return line.opacity * (0.55 + 0.45 * Math.cos((time / 1000) * Math.PI * 2))
    default:
      return line.opacity
  }
}

/**
 * A wide line as triangles, in world coordinates (y up): a quad along each leg,
 * `width` wide across it and flat (a riser gets a side of its own), and a square
 * at each joint so that turns have no gap. With a pattern, only the dashes,
 * shifted along the line by `offset`.
 */
export function ribbon(
  points: readonly (readonly number[])[],
  width: number,
  pattern: { dash: number; gap: number; offset: number } | null = null,
): Float32Array {
  const out: number[] = []
  const half = width / 2
  const quad = (p: readonly number[], q: readonly number[]) => {
    let [sx, sz] = [-(q[2]! - p[2]!), q[0]! - p[0]!]
    const length = Math.hypot(sx, sz)
    ;[sx, sz] = length < 1e-9 ? [half, 0] : [(sx / length) * half, (sz / length) * half]
    const a = [p[0]! + sx, p[1]!, p[2]! + sz]
    const b = [p[0]! - sx, p[1]!, p[2]! - sz]
    const c = [q[0]! + sx, q[1]!, q[2]! + sz]
    const d = [q[0]! - sx, q[1]!, q[2]! - sz]
    out.push(...a, ...b, ...c, ...c, ...b, ...d)
  }
  // Dashes shorter than a tenth of a millimetre are drawn solid.
  const period = pattern && pattern.dash + pattern.gap > 1e-4 ? pattern.dash + pattern.gap : 0
  let phase = pattern && period > 0 ? ((pattern.offset % period) + period) % period : 0
  for (let i = 1; i < points.length; i++) {
    const p = points[i - 1]!
    const q = points[i]!
    const length = Math.hypot(q[0]! - p[0]!, q[1]! - p[1]!, q[2]! - p[2]!)
    if (length < 1e-9) continue
    if (!pattern || period <= 0) {
      quad(p, q)
      continue
    }
    const at = (t: number) => p.map((v, k) => v + (q[k]! - v) * (t / length))
    let t = 0
    while (t < length) {
      const dashing = phase < pattern.dash
      // At least a micrometre on: rounding must never stall the walk along the leg.
      const step = Math.max(dashing ? pattern.dash - phase : period - phase, 1e-6)
      const end = Math.min(length, t + step)
      if (dashing) quad(at(t), at(end))
      phase = (phase + (end - t)) % period
      t = end
    }
  }
  if (!pattern) {
    for (const p of points.slice(1, -1)) {
      const [x, y, z] = p as [number, number, number]
      const corners = [
        [x - half, y, z - half],
        [x + half, y, z - half],
        [x - half, y, z + half],
        [x + half, y, z + half],
      ]
      out.push(...corners[0]!, ...corners[1]!, ...corners[2]!)
      out.push(...corners[2]!, ...corners[1]!, ...corners[3]!)
    }
  }
  return new Float32Array(out)
}

/**
 * The parts of a link drawn: those on floors shown (in trays, only when the link
 * is revealed) and, in 3D, the risers between floors both shown, from where the
 * cable leaves a floor to where it reaches the next. A riser's points are
 * measured from the level of the floor it leaves.
 */
export function drawnRoutes(
  routes: readonly Route[],
  frame: Pick<LinkFrame, 'mode' | 'shown' | 'base'>,
  revealed: boolean,
): Route[] {
  const drawn: Route[] = []
  routes.forEach((route, index) => {
    if (frame.shown(route.floor) && (!route.tray || revealed)) drawn.push(route)
    const next = routes[index + 1]
    if (frame.mode !== '3d' || !next || next.floor === route.floor) return
    const from = route.points[route.points.length - 1]
    const to = next.points[0]
    if (!from || !to || !frame.shown(route.floor) || !frame.shown(next.floor)) return
    const rise = frame.base(next.floor) - frame.base(route.floor)
    drawn.push({ floor: route.floor, points: [from, [to[0], to[1], rise + to[2]]], tray: null })
  })
  return drawn
}

/** Everything the layer needs from the engine, each frame. */
export interface LinkFrame {
  mode: '2d' | '3d'
  /** Where an entity is drawn now, if it is. */
  ends(id: string): EndPose | undefined
  /** Whether a floor is drawn, and its height in the world. */
  shown(floor: string): boolean
  base(floor: string): number
  pixelsPerMetre: number
  time: number
  /** Links shown whole and emphasized: the one selected, those traced from an entity. */
  revealed?: ReadonlySet<string>
}

interface Drawn {
  link: LiveLink
  routes: Route[]
  /** What needs new objects when it changes: the mode, the style, the shape of the routes. */
  structure: string
  /** The positions drawn, to the millimetre. */
  positions: string
  objects: Part[]
}

/** One object of a drawn link: a thin line, a ribbon (the line or its casing), an arrow. */
interface Part {
  object: THREE.Line | THREE.Mesh
  route: number
  casing: boolean
  /** Ribbons: the width they were built with (metres), and their dashes then. */
  ribbon?: { width: number; key: string }
}

/** Draws the links of a `LinkModel`, and finds the one under the pointer. */
export class LinkLayer {
  readonly group = new THREE.Group()
  /** The link under the pointer: drawn wider and fully opaque. */
  hovered: string | null = null
  private readonly drawn = new Map<string, Drawn>()

  constructor() {
    this.group.name = 'links'
  }

  /** The routes drawn now, by link id (for picking and checks). */
  routes(): ReadonlyMap<string, Route[]> {
    return new Map([...this.drawn].map(([id, drawn]) => [id, drawn.routes]))
  }

  update(model: LinkModel, frame: LinkFrame): void {
    for (const [id, drawn] of this.drawn) {
      if (!model.links.has(id)) this.drop(id, drawn)
    }
    const all = new Map<string, Route[]>()
    for (const link of model.links.values()) all.set(link.id, routeOf(link, frame.ends))
    fanOut(all)
    const arrowScale = Math.round(Math.log2(Math.max(frame.pixelsPerMetre, 1e-3)) * 2)
    for (const link of model.links.values()) {
      const revealed = frame.revealed?.has(link.id) ?? false
      const routes = drawnRoutes(all.get(link.id)!, frame, revealed)
      const hovered = link.id === this.hovered || revealed
      const arrows = link.widget.line.arrows === 'none' ? '' : `|${arrowScale}`
      const structure = `${frame.mode}|${hovered}|${JSON.stringify(link.widget.line)}${arrows}|${routes
        .map((r) => `${r.floor}:${r.points.length}`)
        .join(',')}`
      const positions = routes
        .map((r) => r.points.map((p) => p.map((v) => v.toFixed(3)).join(',')).join(';'))
        .join('|')
      let drawn = this.drawn.get(link.id)
      if (!drawn || drawn.structure !== structure) {
        if (drawn) this.drop(link.id, drawn)
        drawn = {
          link,
          routes,
          structure,
          positions,
          objects: this.build(link, routes, frame, hovered),
        }
        this.drawn.set(link.id, drawn)
      } else if (drawn.positions !== positions) {
        drawn.routes = routes
        drawn.positions = positions
        this.move(drawn, frame)
      }
      drawn.link = link
      this.style(drawn, frame, hovered)
    }
  }

  /** The link whose route passes closest to a screen point, within `LINK_PICK_PX`. */
  linkAt(
    x: number,
    y: number,
    toScreen: (point: Vec3, floor: string) => { x: number; y: number },
  ): string | null {
    let best: string | null = null
    let bestDistance = LINK_PICK_PX
    for (const [id, drawn] of this.drawn) {
      for (const route of drawn.routes) {
        const screen = route.points.map((p) => {
          const s = toScreen(p, route.floor)
          return [s.x, s.y]
        })
        const distance = distanceToPolyline(x, y, screen)
        if (distance <= bestDistance) {
          best = id
          bestDistance = distance
        }
      }
    }
    return best
  }

  dispose(): void {
    for (const [id, drawn] of this.drawn) this.drop(id, drawn)
  }

  private drop(id: string, drawn: Drawn): void {
    for (const { object } of drawn.objects) {
      this.group.remove(object)
      object.geometry.dispose()
      ;(object.material as THREE.Material).dispose()
    }
    this.drawn.delete(id)
  }

  /** A route's points in the world: on the floor in 2D, at their height in 3D. */
  private world(route: Route, frame: LinkFrame): number[][] {
    const base = frame.base(route.floor)
    const points: number[][] = []
    for (const [x, y, z] of route.points) {
      const point = siteToWorld(x, y, frame.mode === '3d' ? base + z : base + LIFT_2D)
      const last = points[points.length - 1]
      // In 2D a riser to a tray is a point: a leg of no length draws nothing.
      if (!last || last.some((v, i) => Math.abs(v - point[i]!) > 1e-6)) points.push(point)
    }
    if (points.length === 1) points.push(points[0]!)
    return points
  }

  /** Chevrons at the ends the line's `arrows` names, `ARROW_PX` long on the screen. */
  private arrows(link: LiveLink, routes: Route[], frame: LinkFrame): Drawn['objects'] {
    const { arrows, color } = link.widget.line
    if (arrows === 'none' || !routes.length) return []
    const size = ARROW_PX / Math.max(frame.pixelsPerMetre, 1e-6)
    const first = routes[0]!
    const last = routes[routes.length - 1]!
    const ends: { route: Route; tip: Vec3; from: Vec3; index: number }[] = []
    if ((arrows === 'a' || arrows === 'both') && first.points.length > 1)
      ends.push({ route: first, tip: first.points[0]!, from: first.points[1]!, index: 0 })
    if ((arrows === 'b' || arrows === 'both') && last.points.length > 1) {
      const n = last.points.length
      const index = routes.length - 1
      ends.push({ route: last, tip: last.points[n - 1]!, from: last.points[n - 2]!, index })
    }
    return ends.map(({ route, tip, from, index }) => {
      const [dx, dy] = [tip[0] - from[0], tip[1] - from[1]]
      const length = Math.hypot(dx, dy) || 1
      const [ux, uy] = [dx / length, dy / length]
      const wing = (side: number): Vec3 => [
        tip[0] - ux * size - uy * size * 0.5 * side,
        tip[1] - uy * size + ux * size * 0.5 * side,
        tip[2],
      ]
      const chevron: Route = { floor: route.floor, points: [wing(1), tip, wing(-1)] }
      const geometry = new THREE.BufferGeometry()
      geometry.setAttribute(
        'position',
        new THREE.Float32BufferAttribute(this.world(chevron, frame).flat(), 3),
      )
      const object = new THREE.Line(
        geometry,
        new THREE.LineBasicNodeMaterial({
          color: new THREE.Color(color),
          transparent: true,
          depthTest: frame.mode === '3d',
          depthWrite: false,
        }),
      )
      object.renderOrder = ENTITY_ORDER - 2
      object.userData = { link: link.id, arrow: true }
      return { object, route: index, casing: false }
    })
  }

  private build(
    link: LiveLink,
    routes: Route[],
    frame: LinkFrame,
    hovered: boolean,
  ): Drawn['objects'] {
    const line = link.widget.line
    const objects: Drawn['objects'] = []
    const depthTest = frame.mode === '3d'
    const width = line.width + (hovered ? 1 : 0)
    routes.forEach((route, index) => {
      if (route.points.length < 2) return
      const points = this.world(route, frame)
      if (line.casing) {
        const casing = this.mesh(line.casing, depthTest)
        casing.renderOrder = ENTITY_ORDER - 3
        objects.push({ object: casing, route: index, casing: true, ribbon: { width: 0, key: '' } })
      }
      if (line.unit === 'px' && width <= THIN_PX) {
        const thin = this.thin(points.flat(), line, depthTest)
        thin.renderOrder = ENTITY_ORDER - 2
        thin.userData = { link: link.id }
        objects.push({ object: thin, route: index, casing: false })
      } else {
        const wide = this.mesh(line.color, depthTest)
        wide.renderOrder = ENTITY_ORDER - 2
        wide.userData = { link: link.id }
        objects.push({ object: wide, route: index, casing: false, ribbon: { width: 0, key: '' } })
      }
    })
    objects.push(...this.arrows(link, routes, frame))
    for (const { object } of objects) {
      object.frustumCulled = false
      this.group.add(object)
    }
    return objects
  }

  /** New positions for the same objects (an end moved). */
  private move(drawn: Drawn, frame: LinkFrame): void {
    const isArrow = (o: Part) => Boolean((o.object.userData as { arrow?: boolean }).arrow)
    for (const { object } of drawn.objects.filter(isArrow)) {
      this.group.remove(object)
      object.geometry.dispose()
      ;(object.material as THREE.Material).dispose()
    }
    drawn.objects = drawn.objects.filter((o) => !isArrow(o))
    for (const arrow of this.arrows(drawn.link, drawn.routes, frame)) {
      arrow.object.frustumCulled = false
      this.group.add(arrow.object)
      drawn.objects.push(arrow)
    }
    for (const part of drawn.objects) {
      if (part.ribbon) {
        part.ribbon.key = '' // built again with the next style
        continue
      }
      const line = part.object as THREE.Line
      const positions = this.world(drawn.routes[part.route]!, frame).flat()
      line.geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
      if ('dashSize' in (line.material as object)) line.computeLineDistances()
    }
  }

  private thin(positions: number[], line: ResolvedLine, depthTest: boolean): THREE.Line {
    const geometry = new THREE.BufferGeometry()
    geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3))
    const options = {
      color: new THREE.Color(line.color),
      transparent: true,
      depthTest,
      depthWrite: false,
    }
    const dashed = line.dash.length > 0 || line.flow !== 0
    const material = dashed
      ? new THREE.LineDashedNodeMaterial(options)
      : new THREE.LineBasicNodeMaterial(options)
    const object = new THREE.Line(geometry, material)
    if (dashed) object.computeLineDistances()
    return object
  }

  /** An empty ribbon: `style` gives it its triangles, which depend on the zoom and time. */
  private mesh(color: string, depthTest: boolean): THREE.Mesh {
    return new THREE.Mesh(
      new THREE.BufferGeometry(),
      new THREE.MeshBasicNodeMaterial({
        color: new THREE.Color(color),
        transparent: true,
        depthTest,
        depthWrite: false,
        side: THREE.DoubleSide,
      }),
    )
  }

  /** What changes with the zoom and the time: widths and dashes in pixels, flow, effects. */
  private style(drawn: Drawn, frame: LinkFrame, hovered: boolean): void {
    const line = drawn.link.widget.line
    const opacity = hovered ? 1 : effectOpacity(line, frame.time)
    // Flow: dashes (6 px by default) moving along the line, `flow` units per second.
    const flowing = line.flow && !line.dash.length ? { ...line, dash: [6, 4] } : line
    const pattern = dashes(flowing, frame.pixelsPerMetre)
    const scale = line.unit === 'px' ? 1 / Math.max(frame.pixelsPerMetre, 1e-6) : 1
    const offset = -(frame.time / 1000) * line.flow * scale
    const width = (line.width + (hovered ? 1 : 0)) * scale
    for (const part of drawn.objects) {
      const material = part.object.material as THREE.Material & {
        dashSize?: number
        gapSize?: number
      }
      material.opacity = opacity
      if (part.ribbon) {
        const wide = part.casing ? width + (line.unit === 'px' ? 2 * scale : width * 0.6) : width
        const dashed = part.casing || !pattern ? null : { ...pattern, offset }
        const key = `${wide.toFixed(4)}|${dashed ? `${dashed.dash.toFixed(4)},${dashed.gap.toFixed(4)},${dashed.offset.toFixed(3)}` : ''}`
        if (key !== part.ribbon.key) {
          const points = this.world(drawn.routes[part.route]!, frame)
          part.object.geometry.setAttribute(
            'position',
            new THREE.Float32BufferAttribute(ribbon(points, wide, dashed), 3),
          )
          part.ribbon = { width: wide, key }
        }
        continue
      }
      if (pattern && 'dashSize' in material) {
        material.dashSize = pattern.dash
        material.gapSize = pattern.gap
        ;(material as { dashOffset?: number }).dashOffset = offset
      }
    }
  }
}
