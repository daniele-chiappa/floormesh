import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import { History, SketchModel, type EditorController } from '@floormesh/engine/editor'
import { setLocale } from '@/i18n'
import PropertiesPanel from '../editor/PropertiesPanel.vue'

function editorWith(
  properties: Record<string, unknown>,
  what: { layer: string; generator: string } = { layer: 'openings', generator: 'door' },
) {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: [
            [5, 0],
            [6, 0],
          ],
        },
        properties: { ...what, id: 'd1', ...properties },
      },
    ],
  })
  const history = new History(document)
  const editor = { history, document, selection: { set: () => {} } } as unknown as EditorController
  const panel = mount(PropertiesPanel, {
    props: { editor, items: [document.get('d1')!], widgets: [], entities: ['C1', 'RX'] },
  })
  return { document, history, panel }
}

describe('the properties of a door', () => {
  it('link its devices by role, from the entities suggested', async () => {
    const { document, history, panel } = editorWith({ sources: 'command:RX' })
    expect((panel.get('input[name=prop-source-command]').element as HTMLInputElement).value).toBe(
      'RX',
    )
    expect(panel.findAll('#entity-ids option').map((o) => o.attributes('value'))).toEqual([
      'C1',
      'RX',
    ])
    await panel.get('input[name=prop-source-contact]').setValue('C1')
    expect(document.get('d1')!.properties.sources).toBe('contact:C1, command:RX')
    history.undo()
    expect(document.get('d1')!.properties.sources).toBe('command:RX')
    expect(panel.find('select[name=prop-hinge]').exists()).toBe(true)
  })

  it('flip a door drawn as a line: it opens towards the other side', async () => {
    const { document, history, panel } = editorWith({})
    await panel.get('button[name=flip-opening]').trigger('click')
    expect(document.get('d1')!.geometry.coordinates).toEqual([
      [6, 0],
      [5, 0],
    ])
    history.undo()
    expect(document.get('d1')!.geometry.coordinates[0]).toEqual([5, 0])
  })
})

describe('the properties in Italian (ADR-0074)', () => {
  afterEach(() => setLocale('en', false))

  it('name the fields, their options, what the generator uses and the devices’ roles', async () => {
    setLocale('it', false)
    const { panel } = editorWith({ sources: 'command:RX' })
    expect(panel.get('h2').text()).toBe('Proprietà')
    const labels = panel.findAll('label.field').map((l) => l.text())
    expect(labels.some((l) => l.startsWith('Nome'))).toBe(true)
    expect(labels.some((l) => l.startsWith('Si apre'))).toBe(true)
    expect(
      panel
        .get('select[name=prop-hinge]')
        .findAll('option')
        .map((o) => o.text()),
    ).toEqual(['sinistra', 'destra'])
    expect(panel.get('input[name=prop-height]').attributes('placeholder')).toBe('2.1')
    expect(panel.get('fieldset.sources legend').text()).toBe('Dispositivi')
    expect(panel.get('fieldset.sources').text()).toContain('contatto')
    expect(panel.get('button[name=flip-opening]').text()).toBe('Gira: apri verso l’altro lato')
  })
})

describe('the properties of stairs', () => {
  it('reverse them: they climb from the other end, on the same side of their line', async () => {
    const { document, history, panel } = editorWith(
      { side: 'left' },
      { layer: 'stairs', generator: 'stairs' },
    )
    expect(panel.find('button[name=flip-opening]').exists()).toBe(false)
    await panel.get('button[name=reverse-stairs]').trigger('click')
    expect(document.get('d1')!.geometry.coordinates).toEqual([
      [6, 0],
      [5, 0],
    ])
    expect(document.get('d1')!.properties.side).toBe('right')
    history.undo()
    expect(document.get('d1')!.geometry.coordinates[0]).toEqual([5, 0])
    expect(document.get('d1')!.properties.side).toBe('left')
  })

  it('reverse a ramp on its axis: no side is written', async () => {
    const { document, panel } = editorWith({}, { layer: 'ramps', generator: 'ramp' })
    await panel.get('button[name=reverse-stairs]').trigger('click')
    expect(document.get('d1')!.geometry.coordinates[0]).toEqual([6, 0])
    expect('side' in document.get('d1')!.properties).toBe(false)
  })
})
