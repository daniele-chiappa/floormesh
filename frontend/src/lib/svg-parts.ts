/**
 * The parts of an SVG icon, as the studio tags them: each filled shape belongs
 * to the part named by its own `data-part` or by its nearest group's, as the
 * server reads it when it turns the icon into a mesh. Only filled shapes count:
 * strokes, text and images are ignored there.
 */
import DOMPurify from 'dompurify'

const SHAPES = 'path, rect, circle, ellipse, polygon, polyline'

function parse(svg: string): Document | null {
  const document = new DOMParser().parseFromString(svg, 'image/svg+xml')
  if (document.querySelector('parsererror') || document.documentElement.localName !== 'svg') {
    return null
  }
  return document
}

/** The shapes of the icon, in document order. */
function shapes(document: Document): Element[] {
  return [...document.querySelectorAll(SHAPES)].filter((el) => el.getAttribute('fill') !== 'none')
}

const TAGGED = '[data-part]:not([data-part=""])'

/** The part a shape belongs to: its `data-part`, or its nearest group's (an empty one inherits). */
export function partOf(element: Element): string | null {
  return element.closest(TAGGED)?.getAttribute('data-part') ?? null
}

export interface IconShape {
  index: number
  tag: string
  part: string | null
}

/** Every filled shape with its part; `null` when the text is not an SVG file. */
export function iconShapes(svg: string): IconShape[] | null {
  const document = parse(svg)
  if (!document) return null
  return shapes(document).map((el, index) => ({ index, tag: el.localName, part: partOf(el) }))
}

/** The parts the icon uses, sorted. */
export function partsIn(svg: string): string[] {
  const found = iconShapes(svg) ?? []
  return [...new Set(found.flatMap((s) => (s.part ? [s.part] : [])))].sort()
}

/**
 * Put shape `index` in `part` (`null`: in none). The shape's own `data-part`
 * is set, so it wins over its group's. To take a shape out of its group's part,
 * the group's part moves down to the group's other shapes.
 */
export function setPart(svg: string, index: number, part: string | null): string {
  const document = parse(svg)
  if (!document) return svg
  const all = shapes(document)
  const shape = all[index]
  if (!shape) return svg
  if (part) {
    shape.setAttribute('data-part', part)
  } else {
    shape.removeAttribute('data-part')
    for (let group = shape.closest(TAGGED); group; group = shape.closest(TAGGED)) {
      const inside = all.filter((el) => el !== shape && group.contains(el))
      const before = inside.map(partOf)
      group.removeAttribute('data-part')
      inside.forEach((el, i) => {
        if (partOf(el) !== before[i]) el.setAttribute('data-part', before[i] ?? '')
      })
    }
  }
  return new XMLSerializer().serializeToString(document)
}

/** Rename a part in the icon (every `data-part` naming it). */
export function renameInIcon(svg: string, from: string, to: string | null): string {
  const document = parse(svg)
  if (!document) return svg
  for (const el of document.querySelectorAll('[data-part]')) {
    if (el.getAttribute('data-part') !== from) continue
    if (to) el.setAttribute('data-part', to)
    else el.removeAttribute('data-part')
  }
  return new XMLSerializer().serializeToString(document)
}

/**
 * The icon as markup to show and click in the page: sanitized (the server
 * refuses unsafe files, this is a second guard), each shape numbered with
 * `data-shape`, the selected one marked with `data-selected`.
 */
export function clickableIcon(svg: string, selected: number | null = null): string | null {
  const document = parse(svg)
  if (!document) return null
  shapes(document).forEach((el, index) => {
    el.setAttribute('data-shape', String(index))
    if (index === selected) el.setAttribute('data-selected', '')
  })
  const markup = new XMLSerializer().serializeToString(document)
  return DOMPurify.sanitize(markup, {
    USE_PROFILES: { svg: true, svgFilters: true },
    ADD_ATTR: ['data-shape', 'data-part', 'data-selected'],
  })
}

/** Declared parts the icon does not use, and parts it uses that are not declared. */
export function partProblems(
  declared: string[],
  svg: string,
): { unused: string[]; undeclared: string[] } {
  const used = partsIn(svg)
  return {
    unused: declared.filter((p) => !used.includes(p)),
    undeclared: used.filter((p) => !declared.includes(p)),
  }
}

/** The icon's frame (`viewBox`, or `width` and `height`), as width and height. */
export function iconFrame(svg: string): [number, number] | null {
  const document = parse(svg)
  if (!document) return null
  const root = document.documentElement
  const box = root
    .getAttribute('viewBox')
    ?.trim()
    .split(/[\s,]+/)
    .map(Number)
  if (box?.length === 4 && box[2]! > 0 && box[3]! > 0) return [box[2]!, box[3]!]
  const width = parseFloat(root.getAttribute('width') ?? '')
  const height = parseFloat(root.getAttribute('height') ?? '')
  return width > 0 && height > 0 ? [width, height] : null
}
