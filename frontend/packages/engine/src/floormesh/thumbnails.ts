/**
 * Widget thumbnails for catalogs and palettes: the icon mesh the engine draws,
 * turned into a small SVG (one polygon per triangle), with the widget's base
 * part colours. Built from the preloaded mesh, never from uploaded markup.
 */

import * as THREE from 'three/webgpu'

import type { WidgetLibrary } from './widgets'

const color = new THREE.Color()

/**
 * The widget's base icon as SVG markup, or `null` if it has none. `colors`
 * replace the base colours of some parts (the studio, before saving).
 */
export function iconSvg(
  library: WidgetLibrary,
  widgetId: string,
  colors: Record<string, string | null | undefined> = {},
): string | null {
  const info = library.info(widgetId)
  const icon = info?.spec.base.view2d?.icon
  const found = icon ? library.mesh(widgetId, icon) : undefined
  if (!info || !found) return null
  const geometry = found.mesh.geometry
  const position = geometry.getAttribute('position')
  const vertexColor = geometry.getAttribute('color')
  const part = geometry.getAttribute('_part')
  const parts = library.parts(widgetId)
  const overrides = parts.map(
    (name) => (name in colors ? colors[name] : info.spec.base.parts?.[name]?.color) ?? null,
  )

  // Mesh space is y-up (x, z = -site y); on the page, y grows downwards: svg (x, z).
  let minX = Infinity
  let minY = Infinity
  let maxX = -Infinity
  let maxY = -Infinity
  for (let i = 0; i < position.count; i++) {
    minX = Math.min(minX, position.getX(i))
    maxX = Math.max(maxX, position.getX(i))
    minY = Math.min(minY, position.getZ(i))
    maxY = Math.max(maxY, position.getZ(i))
  }
  if (!Number.isFinite(minX)) return null
  const size = Math.max(maxX - minX, maxY - minY) || 1
  const seam = (size / 200).toFixed(4) // hides the hairlines between triangles
  const round = (n: number) => Math.round(n * 1e4) / 1e4
  const polygons: string[] = []
  for (let i = 0; i + 2 < position.count; i += 3) {
    const partIndex = part ? part.getX(i) : -1
    const override = partIndex >= 0 ? overrides[partIndex] : null
    const fill = override
      ? override
      : `#${color
          .setRGB(
            vertexColor.getX(i),
            vertexColor.getY(i),
            vertexColor.getZ(i),
            THREE.LinearSRGBColorSpace,
          )
          .getHexString()}`
    const points = [i, i + 1, i + 2]
      .map((v) => `${round(position.getX(v))},${round(position.getZ(v))}`)
      .join(' ')
    polygons.push(
      `<polygon points="${points}" fill="${fill}" stroke="${fill}" stroke-width="${seam}"/>`,
    )
  }
  const pad = size * 0.05
  const viewBox = [minX - pad, minY - pad, maxX - minX + 2 * pad, maxY - minY + 2 * pad]
    .map(round)
    .join(' ')
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${viewBox}">${polygons.join('')}</svg>`
}

/** The thumbnail as a URL for `<img src>`. */
export function iconUrl(
  library: WidgetLibrary,
  widgetId: string,
  colors: Record<string, string | null | undefined> = {},
): string | null {
  const svg = iconSvg(library, widgetId, colors)
  return svg ? `data:image/svg+xml,${encodeURIComponent(svg)}` : null
}
