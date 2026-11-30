import { afterEach, describe, expect, it } from 'vitest'

import { i18n, setLocale } from '@/i18n'
import {
  FIELDS,
  fieldFallback,
  fieldLabel,
  formatSources,
  layerName,
  optionLabel,
  parseField,
  parseSources,
  PRESETS,
  WALL_TYPES,
  wallTypeName,
} from '../sketch-layers'

describe('the openings of the sketch', () => {
  it('are drawn on the layer openings, as lines or points', () => {
    const openings = PRESETS.filter((p) => p.layer === 'openings')
    expect(openings.map((p) => p.generator)).toEqual(['door', 'gate', 'sectional-door', 'window'])
    expect(openings.every((p) => p.kinds.includes('line') && p.kinds.includes('point'))).toBe(true)
    expect(FIELDS.window!.find((f) => f.key === 'sill')?.fallback).toBe('1')
    expect(
      parseField(
        FIELDS.door!.find((f) => f.key === 'leaves')!,
        '2',
      ),
    ).toBe(2)
  })

  it('link their devices by role, as text or as a list', () => {
    expect(parseSources('contact:C1, actuator: P1 ,command:RX, hinge:X')).toEqual({
      contact: 'C1',
      actuator: 'P1',
      command: 'RX',
    })
    expect(parseSources([{ entity: 'C2', role: 'contact' }])).toEqual({ contact: 'C2' })
    expect(parseSources(undefined)).toEqual({})
    expect(formatSources({ command: 'RX', contact: 'C1', actuator: ' ' })).toBe(
      'contact:C1, command:RX',
    )
    expect(formatSources({})).toBeUndefined()
  })
})

describe('the walls of the sketch', () => {
  it('say whether they are cut down, or leave it to their type', () => {
    const field = (key: string) => FIELDS.wall!.find((f) => f.key === key)!

    expect(parseField(field('keep_whole'), 'true')).toBe(true)
    expect(parseField(field('always_low'), 'false')).toBe(false) // over a type that says yes
    expect(parseField(field('always_low'), '')).toBeUndefined()
  })
})

describe('the fields’ texts (ADR-0074)', () => {
  afterEach(() => setLocale('en', false))
  const field = (generator: string, key: string) => FIELDS[generator]!.find((f) => f.key === key)!

  it('are, in English, those the panel has always shown', () => {
    expect(fieldLabel('zone', field('zone', 'type'))).toBe('Zone type')
    expect(fieldLabel('rack', field('rack', 'column_step'))).toBe('Column step (2: odd or even)')
    expect(fieldLabel('window', field('window', 'width'))).toBe('Width (drawn as a point)')
    expect(fieldLabel(null, { key: 'name', type: 'text' })).toBe('Name')
    expect(fieldFallback('zone', field('zone', 'ceiling'))).toBe('none: the building’s')
    expect(fieldFallback('rack', field('rack', 'code_pattern'))).toBe(
      'e.g. {aisle:02}-{column:02}-{level}{slot?}',
    )
    expect(fieldFallback('door', field('door', 'panels'))).toBe('4 folding, 5 sectional, else 1')
    expect(fieldFallback('wall', field('wall', 'thickness'))).toBe('0.2')
    expect(fieldFallback('zone', field('zone', 'type'))).toBe('')
    expect(optionLabel('wall', field('wall', 'side'), '')).toBe('its axis')
    expect(optionLabel('wall', field('wall', 'keep_whole'), 'true')).toBe('yes')
    expect(optionLabel('door', field('door', 'motion'), 'fold')).toBe('fold (accordion)')
    expect(optionLabel('door', field('door', 'motion'), 'swing')).toBe('swing')
    expect(optionLabel('door', field('door', 'leaves'), '2')).toBe('2')
    for (const type of WALL_TYPES) expect(wallTypeName(type)).toBe(type.name)
    // Presets have a text each; the interface may word them better than the backend
    // (`Zone: AGV`, not `Zone: agv`).
    expect(PRESETS.filter((preset) => !i18n.global.te(`presets.${preset.id}`))).toEqual([])
  })

  it('are in the interface’s texts, every field’s name and every word it shows', () => {
    const { te } = i18n.global
    const group = (g: string) =>
      ['door', 'gate', 'sectional-door', 'window'].includes(g) ? 'opening' : g
    const missing = Object.entries(FIELDS).flatMap(([generator, fields]) =>
      fields.flatMap((f) => {
        const at = `fields.${group(generator)}.${f.key}`
        return [
          `${at}.label`,
          // Every option but a number (a door's leaves).
          ...(f.options ?? [])
            .filter((o) => !/^\d+$/.test(o))
            .map((o) => `${at}.options.${o === '' ? '_' : o}`),
        ].filter((key) => !te(key))
      }),
    )
    expect(missing).toEqual([])
    // A default in words is the texts'; the fields keep only values.
    const worded = Object.values(FIELDS).flatMap((fields) =>
      fields.filter((f) => f.fallback !== undefined && !/^\d+(\.\d+)?$/.test(f.fallback)),
    )
    expect(worded).toEqual([])
  })

  it('follow the interface’s language; a map’s own kinds of walls keep their names', () => {
    setLocale('it', false)
    expect(fieldLabel('wall', field('wall', 'type'))).toBe('Tipo')
    expect(fieldLabel('window', field('window', 'sill'))).toBe('Davanzale')
    expect(fieldLabel(null, { key: 'name', type: 'text' })).toBe('Nome')
    expect(optionLabel('zone', field('zone', 'type'), 'danger')).toBe('pericolo')
    expect(optionLabel('wall', field('wall', 'side'), '')).toBe('il suo asse')
    expect(optionLabel('door', field('door', 'leaves'), '2')).toBe('2')
    expect(fieldFallback('rack', field('rack', 'code_pattern'))).toBe(
      'es. {aisle:02}-{column:02}-{level}{slot?}',
    )
    expect(fieldFallback('wall', field('wall', 'height'))).toBe('3')
    expect(fieldFallback('door', field('door', 'panels'))).toBe('4 a libro, 5 sezionale, se no 1')
    expect(optionLabel('rack', field('rack', 'type'), 'pallet')).toBe('scaffale portapallet')
    expect(wallTypeName({ id: 'masonry-30', name: 'Masonry 30 cm' })).toBe('Muratura 30 cm')
    expect(wallTypeName({ id: 'masonry-30', name: 'Our masonry' })).toBe('Our masonry')
  })
})

describe('the sketch’s layers (ADR-0074)', () => {
  afterEach(() => setLocale('en', false))

  it('have a name, those new shapes are drawn on; any other keeps its id', () => {
    expect(PRESETS.filter((preset) => layerName(preset.layer) === null)).toEqual([])
    expect(layerName('walls')).toBe('Walls')
    expect(layerName('openings')).toBe('Doors and windows')
    expect(layerName('zone:agv')).toBe('Zone: AGV')
    expect(layerName('A-WALL')).toBeNull()
    expect(layerName('fields')).toBeNull()

    setLocale('it', false)
    expect(layerName('walls')).toBe('Muri')
    expect(layerName('rooms')).toBe('Locali')
    expect(layerName('zone:danger')).toBe('Zona: pericolo')
    expect(layerName('trays')).toBe('Passerelle portacavi')
  })
})
