/**
 * Walking routes drawn over a floor (ADR-0028, ADR-0065): a journey tried in the map
 * editor, as a scene of its own laid over the floor's. Its legs on the floor shown are
 * drawn plain, those on other floors faded; in 3D each point stands at its height above
 * the floor shown, so that the line climbs the stairs. A vehicle's (ADR-0066) has the band
 * it takes going by under its line.
 */
import type { FloorScene, Journey, Refusal } from '@floormesh/contracts'

import shared from '../../../contracts/presets.json'
import { i18n } from '@/i18n'
import { formatNumber } from '@/lib/format'

/** Someone or something a route is tried as: a profile of the map (ADR-0066). */
export interface RouteProfile {
  id: string
  name: string | null
  kind: 'person' | 'vehicle'
  width: number | null
  clearance: number | null
}

/** The profiles a draft has, by its manifest: the built-in ones, and its own over them. */
export function profilesOf(manifest: unknown): RouteProfile[] {
  const found = new Map<string, RouteProfile>()
  const own = (manifest as { profiles?: unknown } | null)?.profiles
  for (const said of [...shared.profiles, ...(Array.isArray(own) ? own : [])]) {
    const p = said as Record<string, unknown>
    if (typeof p.id !== 'string') continue
    found.set(p.id, {
      id: p.id,
      name: typeof p.name === 'string' ? p.name : null,
      kind: p.kind === 'person' ? 'person' : 'vehicle',
      width: typeof p.width === 'number' ? p.width : null,
      clearance: typeof p.clearance === 'number' ? p.clearance : null,
    })
  }
  return [...found.values()]
}

/** How wide a band a vehicle takes going by: its width and its margin on each side;
 * `null` for people. */
export function bandOf(profile: RouteProfile | undefined): number | null {
  if (!profile || profile.kind !== 'vehicle' || profile.width === null) return null
  return profile.width + 2 * (profile.clearance ?? shared.vehicle_clearance)
}

/** Why one does not take a stairs, a ramp or an elevator, in a few words, in the interface's
 * language. */
export function refusalText(refused: Refusal): string {
  return i18n.global.t(`routes.refused.${refused}`)
}

type Point = [number, number]

/** An end of the route: a point of a floor. */
export interface RouteEnd {
  floor: string
  point: Point
}

const ROUTE_COLOR = '#1f6feb'
/** How much a vehicle's band shows, under its line. */
const BAND = 0.2
const VERTICAL_COLOR = '#8250df'
const ENDS_COLOR = '#e24b4a'
/** How much of a leg on another floor shows. */
const FADED = 0.35

type Leg = Journey['legs'][number]

/** An end, a square 0.6 m wide: a short wide line, so that it stands at `z` in 3D. */
function endMark(
  id: string,
  floor: string,
  [x, y]: Point,
  z: number,
  opacity: number,
): FloorScene['primitives'][number] {
  return {
    type: 'polyline',
    id,
    floor,
    layer: 'route',
    kind: 'route-end',
    tags: [],
    properties: { z: [z, z] },
    style: { fill: null, stroke: ENDS_COLOR, stroke_width: 0.6, opacity, pattern: null },
    draw_order: 101,
    points: [
      [x - 0.3, y],
      [x + 0.3, y],
    ],
    width: 0.6,
    closed: false,
  }
}

/** Whether a leg is on the floor shown: a walk there, or a vertical from or to it. */
function shownOn(leg: Leg, floor: string): boolean {
  return leg.kind === 'walk' ? leg.floor === floor : leg.floor === floor || leg.to === floor
}

/**
 * The ends picked so far and the journey between them (if any), over `base`. `elevations`
 * are the floors' (metres), for the heights of the points in 3D (`properties.z`, above
 * the floor shown). A vehicle's journey has its `band` (metres wide) under its walks.
 */
export function journeyScene(
  base: FloorScene,
  ends: RouteEnd[],
  journey: Journey | null,
  elevations: Readonly<Record<string, number>>,
  band: number | null = null,
): FloorScene {
  const floor = base.floor.id
  const level = (id: string) => (elevations[id] ?? 0) - (elevations[floor] ?? 0)
  const primitives: FloorScene['primitives'] = []
  for (const [n, leg] of (journey?.legs ?? []).entries()) {
    if (leg.points.length < 2) continue
    const z =
      leg.kind === 'walk'
        ? leg.points.map(() => level(leg.floor))
        : leg.z.map((h) => level(leg.floor) + h)
    const color = leg.kind === 'walk' ? ROUTE_COLOR : VERTICAL_COLOR
    const points = leg.points.map(([x, y]) => [x, y] as Point) as [Point, Point, ...Point[]]
    if (band !== null && leg.kind !== 'stairs') {
      primitives.push({
        type: 'polyline',
        id: `route-band-${n}`,
        floor,
        layer: 'route',
        kind: 'route-band',
        tags: [],
        properties: { z, leg: leg.kind },
        style: {
          fill: null,
          stroke: color,
          stroke_width: band,
          opacity: shownOn(leg, floor) ? BAND : BAND * FADED,
          pattern: null,
        },
        draw_order: 99,
        points,
        width: band,
        closed: false,
      })
    }
    primitives.push({
      type: 'polyline',
      id: `route-${n}`,
      floor,
      layer: 'route',
      kind: 'route',
      tags: [],
      properties: { z, leg: leg.kind },
      style: {
        fill: null,
        stroke: color,
        stroke_width: 0.3,
        opacity: shownOn(leg, floor) ? 0.9 : FADED,
        pattern: null,
      },
      draw_order: 100,
      points,
      width: 0.3,
      closed: false,
    })
  }
  ends.forEach((end, n) =>
    primitives.push(
      endMark(
        `route-end-${n}`,
        floor,
        end.point,
        level(end.floor),
        end.floor === floor ? 1 : FADED,
      ),
    ),
  )
  return { ...base, primitives }
}

const metres = (m: number) =>
  `${formatNumber(m, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} m`

function seconds(value: number): string {
  return value < 90
    ? `${Math.round(value)} s`
    : `${Math.floor(value / 60)} min ${Math.round(value % 60)} s`
}

/** A journey in a few words: how long it is, how long it takes, the floors it goes by. */
export function describeJourney(journey: Journey | null): string {
  const { t } = i18n.global
  if (!journey) return t('routesPanel.none')
  const verticals = journey.legs.filter((leg) => leg.kind !== 'walk').length
  const by =
    verticals === 0
      ? t('routesPanel.onThisFloor')
      : t('routesPanel.changes', { n: verticals }, verticals)
  return t('routesPanel.journey', {
    length: metres(journey.length),
    time: seconds(journey.seconds),
    by,
  })
}

/** A leg in a few words, for the list of a journey's legs; floors by `name` (their ids). A
 * vehicle `drives`. */
export function describeLeg(
  leg: Leg,
  name: (floor: string) => string = (f) => f,
  drives = false,
): string {
  const { t } = i18n.global
  if (leg.kind === 'walk')
    return t(drives ? 'routesPanel.drive' : 'routesPanel.walk', {
      length: metres(leg.length),
      floor: name(leg.floor),
    })
  const down = (leg.z[leg.z.length - 1] ?? 0) < 0
  const kind = leg.kind === 'stairs' || leg.kind === 'ramp' ? leg.kind : 'elevator'
  return t(`routesPanel.vertical.${kind}`, {
    id: leg.vertical,
    way: down ? t('routesPanel.down') : t('routesPanel.up'),
    floor: name(leg.to),
  })
}

/** How long a leg takes. */
export const legTime = (leg: Leg): string => seconds(leg.seconds)
