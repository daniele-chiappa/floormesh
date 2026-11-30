import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import { EditorController, SketchModel, type EditorItem } from '@floormesh/engine/editor'
import ElevatorPanel from '../editor/ElevatorPanel.vue'
import { setLocale } from '@/i18n'
import { profilesOf } from '@/lib/routes'

const FLOORS = [
  { id: 'F0', name: 'Ground', elevation: 0 },
  { id: 'F1', name: null, elevation: 3.5 },
  { id: 'F2', name: null, elevation: 7 },
]

function setup(properties: Record<string, unknown> = { to: 'F2' }, extra: object = {}) {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'Polygon',
          coordinates: [
            [
              [15, 8],
              [17, 8],
              [17, 10],
              [15, 10],
              [15, 8],
            ],
          ],
        },
        properties: { layer: 'elevators', generator: 'elevator', id: 'lift', ...properties },
      },
    ],
  })
  const editor = new EditorController({
    document,
    scale: () => 20,
    create: () => null,
  })
  const panel = mount(ElevatorPanel, {
    props: { editor, item: document.get('lift')!, floor: 'F0', floors: FLOORS, ...extra },
  })
  // The page gives the panel the item again after each change.
  editor.history.on('change', () => void panel.setProps({ item: document.get('lift')! }))
  const said = () => (document.get('lift') as EditorItem).properties as Record<string, unknown>
  return { editor, panel, said }
}

describe('an elevator’s panel (ADR-0064)', () => {
  it('sets its door on every floor, and a floor that differs', async () => {
    const { panel, said } = setup()

    await panel.find('[name="elevator-door"]').setValue('2')
    expect(said().door).toBe(2)
    await panel.find('[name="elevator-door-F1"]').setValue('none')
    expect(said().doors).toBe('F1:none')
    await panel.find('[name="elevator-door-F1"]').setValue('every')
    expect(said().doors).toBeUndefined()
    await panel.find('[name="elevator-door"]').setValue('0')
    expect(said().door).toBeUndefined()
  })

  it('serves two floors at least, and says so', async () => {
    const { panel, said } = setup()

    await panel.find('[name="elevator-serves-F1"]').setValue(false)
    expect(said().serves).toBe('F0, F2')
    expect(panel.findAll('.door').map((d) => d.find('label').text())).toEqual([
      expect.stringContaining('Its door, every floor'),
      expect.stringContaining('On Ground'),
      expect.stringContaining('On F2'),
    ])
    await panel.find('[name="elevator-serves-F2"]').setValue(false)
    expect(said().serves).toBe('F0, F2')
    expect(panel.find('.error').text()).toBe('An elevator serves two floors at least.')
    await panel.find('[name="elevator-serves-F1"]').setValue(true)
    expect(said().serves).toBeUndefined()
  })

  it('picks a floor’s door’s side with a click on the plan', async () => {
    const { editor, panel, said } = setup()

    await panel.find('[name="elevator-door-pick-F2"]').trigger('click')
    expect(panel.find('.picking').exists()).toBe(true)
    editor.down({ point: [17.2, 9], shift: false, alt: false, mod: false, time: 0 })
    await flushPromises()
    expect(said().doors).toBe('F2:1')
    expect(panel.find('.picking').exists()).toBe(false)
  })

  it('sets who it is for and its capacity, and says who takes it as last built', async () => {
    const info = {
      id: 'lift',
      kind: 'elevator' as const,
      slope: null,
      width: null,
      use: 'both' as const,
      capacity: 11,
      takes: [
        { profile: 'agv', refused: null },
        { profile: 'cart', refused: 'car' as const },
        { profile: 'person', refused: null },
      ],
    }
    const profiles = profilesOf({ profiles: [{ id: 'agv', name: 'Tugger', width: 0.8 }] })
    const { panel, said } = setup({ to: 'F2' }, { info, profiles })

    await panel.find('[name="elevator-for"]').setValue('goods')
    expect(said().for).toBe('goods')
    await panel.find('[name="elevator-for"]').setValue('both')
    expect(said().for).toBeUndefined()
    const capacity = panel.find('[name="elevator-capacity"]')
    expect(capacity.attributes('placeholder')).toBe("11, by its car's floor")
    await capacity.setValue('8')
    expect(said().capacity).toBe(8)
    await capacity.setValue('0') // not a capacity: left as it was
    expect(said().capacity).toBe(8)
    await capacity.setValue('')
    expect(said().capacity).toBeUndefined()

    const rows = panel.findAll('[aria-label="Who takes it"] li').map((li) => li.text())
    expect(rows).toEqual(['✓ Tugger', '✗ cart its car is too small', '✓ Person'])
    await panel.setProps({ info: null })
    expect(panel.text()).toContain('Build the preview to see who takes it.')
  })
})

describe('an elevator’s panel in Italian (ADR-0074)', () => {
  afterEach(() => setLocale('en', false))

  it('says its floors, its door, who it is for and who takes it', async () => {
    setLocale('it', false)
    const info = {
      id: 'lift',
      kind: 'elevator' as const,
      slope: null,
      width: null,
      use: 'both' as const,
      capacity: 11,
      takes: [
        { profile: 'person', refused: null },
        { profile: 'cart', refused: 'car' as const },
      ],
    }
    const { panel } = setup({ to: 'F2' }, { info, profiles: profilesOf(null) })

    expect(panel.find('section').attributes('aria-label')).toBe('Ascensore')
    expect(panel.find('legend').text()).toBe('Ferma ai piani')
    expect(panel.find('[name="elevator-door"] option[value="none"]').text()).toBe('Nessuna')
    expect(panel.find('[name="elevator-door-F1"] option').text()).toBe('Come a ogni piano')
    expect(panel.find('[name="elevator-door-pick"]').text()).toBe('Scegli')
    expect(
      panel
        .find('[name="elevator-for"]')
        .findAll('option')
        .map((o) => o.text()),
    ).toEqual(['Persone e merci', 'Persone', 'Merci (veicoli)'])
    expect(panel.find('[name="elevator-capacity"]').attributes('placeholder')).toBe(
      '11, dalla superficie della cabina',
    )
    const takes = panel.find('[aria-label="Chi ci passa"]')
    expect(takes.find('h3').text()).toBe('Chi ci passa (all’ultima costruzione)')
    expect(takes.findAll('li').map((li) => li.text())).toEqual([
      '✓ Person',
      '✗ cart la cabina è troppo piccola',
    ])

    await panel.find('[name="elevator-serves-F1"]').setValue(false)
    await panel.find('[name="elevator-serves-F2"]').setValue(false)
    expect(panel.find('.error').text()).toBe('Un ascensore ferma ad almeno due piani.')
    await panel.find('[name="elevator-door-pick"]').trigger('click')
    expect(panel.find('.picking').text()).toBe(
      'Clic sul lato della sua porta sulla pianta; Esc annulla.',
    )
    expect(panel.find('.picking kbd').text()).toBe('Esc')
  })
})
