import { describe, expect, it } from 'vitest'

import {
  clickableIcon,
  iconFrame,
  iconShapes,
  partProblems,
  partsIn,
  renameInIcon,
  setPart,
} from '../svg-parts'

const ICON = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">
  <rect x="0" y="0" width="100" height="60" fill="#8a8f98"/>
  <g data-part="lid">
    <rect x="10" y="10" width="80" height="20" fill="#3b7dd8"/>
    <circle cx="50" cy="45" r="5" fill="#3b7dd8"/>
  </g>
  <path d="M0 0 L10 10" fill="none" stroke="#000"/>
</svg>`

describe('the parts of an icon', () => {
  it('are read from shapes and their groups, filled shapes only', () => {
    expect(iconShapes(ICON)).toEqual([
      { index: 0, tag: 'rect', part: null },
      { index: 1, tag: 'rect', part: 'lid' },
      { index: 2, tag: 'circle', part: 'lid' },
    ])
    expect(partsIn(ICON)).toEqual(['lid'])
    expect(iconShapes('<html></html>')).toBeNull()
    expect(iconShapes('not xml <')).toBeNull()
  })

  it('are set by clicking shapes, which then win over their group', () => {
    const body = setPart(ICON, 0, 'body')
    expect(iconShapes(body)![0]!.part).toBe('body')

    const out = setPart(body, 2, null) // leaves the lid group
    expect(iconShapes(out)!.map((s) => s.part)).toEqual(['body', 'lid', null])
    expect(partsIn(out)).toEqual(['body', 'lid'])

    const back = setPart(out, 2, 'lid')
    expect(iconShapes(back)![2]!.part).toBe('lid')
    expect(setPart(ICON, 9, 'x')).toBe(ICON)
  })

  it('are renamed in the icon with the definition', () => {
    const renamed = renameInIcon(setPart(ICON, 0, 'body'), 'lid', 'cover')
    expect(partsIn(renamed)).toEqual(['body', 'cover'])
    expect(partsIn(renameInIcon(renamed, 'cover', null))).toEqual(['body'])
  })

  it('are compared with the declared ones', () => {
    expect(partProblems(['body', 'lid'], ICON)).toEqual({ unused: ['body'], undeclared: [] })
    expect(partProblems([], ICON)).toEqual({ unused: [], undeclared: ['lid'] })
  })

  it('are shown as clickable, sanitized markup', () => {
    const markup = clickableIcon(ICON.replace('<g ', '<g onclick="alert(1)" '), 1)!

    expect(markup).toContain('data-shape="0"')
    expect(markup).toContain('data-shape="2"')
    expect(markup).toMatch(
      /data-shape="1"[^>]*data-selected=""|data-selected=""[^>]*data-shape="1"/,
    )
    expect(markup).not.toContain('onclick')
    expect(markup).toContain('data-part="lid"')
  })

  it('have a frame the widget size should keep', () => {
    expect(iconFrame(ICON)).toEqual([100, 60])
    expect(iconFrame('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"/>')).toEqual([
      40, 20,
    ])
    expect(iconFrame('<svg xmlns="http://www.w3.org/2000/svg"/>')).toBeNull()
  })
})
