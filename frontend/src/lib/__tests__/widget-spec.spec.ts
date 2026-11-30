import { describe, expect, it } from 'vitest'

import { validate } from '../documents'
import {
  document,
  editable,
  eventIds,
  removePart,
  renamePart,
  splitList,
  validPart,
} from '../widget-spec'

const RAW = {
  id: 'bin',
  name: 'Bin',
  parts: ['body', 'lid'],
  base: { view2d: { icon: 'icon.svg', size: [1.2, 0.8] }, parts: { lid: { color: '#3b7dd8' } } },
  states: [{ id: 'full', when: "status == 'full'", parts: { lid: { color: '#e24b4a' } } }],
  events: [{ on: 'zone.entered', duration: '30s', parts: { lid: { effect: 'pulse' } } }],
  custom_field: { kept: true },
}

describe('widget definitions in the studio', () => {
  it('fill in what the forms edit and keep what they do not know', () => {
    const spec = editable({ id: 'x', base: { view2d: { icon: 'i.svg', size: [1, 1] } } })

    expect(spec.match).toEqual({ tags_any: [] })
    expect(spec.parts).toEqual([])
    expect(spec.attributes_schema).toEqual({})
    expect(spec.states).toEqual([])
    expect(editable(RAW).custom_field).toEqual({ kept: true })
  })

  it('save a tidy document the schema accepts', () => {
    const spec = editable(RAW)
    spec.match.where = ''
    spec.interaction = null

    const saved = document(spec)

    expect(saved.match).toBeUndefined()
    expect(saved.interaction).toBeUndefined()
    expect(saved.attributes_schema).toBeUndefined()
    expect(saved.base).toEqual(RAW.base)
    expect(saved.custom_field).toEqual({ kept: true })
    const { custom_field: _extra, ...known } = saved
    expect(validate('WidgetSpec', known)).toEqual([])
    expect(validate('WidgetSpec', saved)).toEqual([
      { path: 'custom_field', message: 'unknown field' },
    ])

    spec.interaction = {
      draggable: true,
      rotatable: false,
      snap: 0,
      within: [],
      floors: [],
      create: false,
    }
    expect(document(spec).interaction).toEqual(spec.interaction)
    expect(document(editable({ id: 'x' })).base).toEqual({ view2d: {} })
  })

  it('rename and remove parts everywhere they are styled', () => {
    const renamed = renamePart(editable(RAW), 'lid', 'cover')

    expect(renamed.parts).toEqual(['body', 'cover'])
    expect(renamed.base.parts).toEqual({ cover: { color: '#3b7dd8' } })
    expect(renamed.states[0]!.parts).toEqual({ cover: { color: '#e24b4a' } })
    expect(renamed.events[0]!.parts).toEqual({ cover: { effect: 'pulse' } })

    const removed = removePart(renamed, 'cover')
    expect(removed.parts).toEqual(['body'])
    expect(removed.base.parts).toEqual({})
    expect(removed.states[0]!.parts).toEqual({})
  })

  it('name event rules like the server, and check part names', () => {
    expect(eventIds(editable(RAW))).toEqual(['zone.entered#0'])
    expect(eventIds({ events: [{ id: 'arrived', on: 'zone.entered' }] })).toEqual(['arrived'])
    expect(validPart('lid')).toBe(true)
    expect(validPart('Lid')).toBe(false)
    expect(validPart('1lid')).toBe(false)
    expect(splitList(' a, b ,, c ')).toEqual(['a', 'b', 'c'])
  })
})
