import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { History, SketchModel, type EditorController } from '@floormesh/engine/editor'
import PropertiesPanel from '../editor/PropertiesPanel.vue'

function editorWith(properties: Record<string, unknown>) {
  const document = SketchModel.from({
    type: 'FeatureCollection',
    features: [
      {
        type: 'Feature',
        geometry: {
          type: 'LineString',
          coordinates: [
            [0, 0],
            [5.4, 0],
          ],
        },
        properties: { layer: 'racks', generator: 'rack', id: 'R', ...properties },
      },
    ],
  })
  const history = new History(document)
  const editor = { history, document, selection: { set: () => {} } } as unknown as EditorController
  const panel = mount(PropertiesPanel, {
    props: { editor, items: [document.get('R')!], widgets: [] },
  })
  // As the editor's page does: the panel gets the item again after each change.
  const refresh = () => panel.setProps({ items: [document.get('R')!] })
  return { document, history, panel, refresh }
}

describe('a rack’s location codes (ADR-0040)', () => {
  it('ask for codes once the rack has bays, and their aisles by side', async () => {
    const plain = editorWith({ levels: 2 }).panel
    expect(plain.find('input[name=prop-code_pattern]').exists()).toBe(false)

    const { panel } = editorWith({ type: 'pallet', double_sided: true })
    expect(panel.find('input[name=prop-code_pattern]').exists()).toBe(true)
    expect(panel.find('input[name=prop-aisle]').exists()).toBe(false) // no pattern yet
    expect(panel.find('.codes').exists()).toBe(false)

    const coded = editorWith({
      type: 'pallet',
      double_sided: true,
      code_pattern: '{aisle}-{column}-{level}',
      aisle: 'A',
    }).panel
    expect(coded.find('input[name=prop-aisle_b]').exists()).toBe(true)
    expect(coded.find('select[name=prop-numbering]').exists()).toBe(true)
  })

  it('show the front side by side, and set a slot’s code by hand, undoably', async () => {
    const { document, history, panel, refresh } = editorWith({
      type: 'pallet',
      levels: 2,
      double_sided: true,
      code_pattern: '{aisle}-{column}-{level}',
      aisle: 'A',
      aisle_b: 'B',
    })

    // Two bays of 2.7 m, two levels: the top level first.
    const cells = () => panel.findAll('.rack-codes td').map((td) => td.text())
    expect(cells()).toEqual(['A-1-2', 'A-2-2', 'A-1-1', 'A-2-1'])
    expect(panel.get('.rack-codes .muted').text()).toBe('8 locations')
    await panel.get('button[name=codes-side-2]').trigger('click')
    expect(cells()).toEqual(['B-1-2', 'B-2-2', 'B-1-1', 'B-2-1'])

    await panel.get('td[data-position="2/1/1/2"]').trigger('click')
    await panel.get('input[name=code-value]').setValue('DOCK-7')
    await panel.get('form.edit').trigger('submit')
    await refresh()
    expect(document.get('R')!.properties.codes).toEqual(['2/1/1/2=DOCK-7'])
    expect(cells()).toContain('DOCK-7')
    expect(panel.get('td[data-position="2/1/1/2"]').classes()).toContain('set')

    await panel.get('td[data-position="1/1/1/2"]').trigger('click')
    await panel.get('button[name=code-none]').trigger('click')
    await refresh()
    expect(document.get('R')!.properties.codes).toEqual(['1/1/1/2=', '2/1/1/2=DOCK-7'])
    expect(panel.get('.rack-codes .muted').text()).toBe('7 locations · 2 set by hand')

    history.undo()
    await refresh()
    expect(document.get('R')!.properties.codes).toEqual(['2/1/1/2=DOCK-7'])
    await panel.get('td[data-position="2/1/1/2"]').trigger('click')
    await panel.get('button[name=code-reset]').trigger('click')
    expect(document.get('R')!.properties.codes).toBeUndefined()
  })

  it('mark codes given twice, and say what is wrong with a pattern', async () => {
    const twice = editorWith({ type: 'pallet', levels: 2, code_pattern: '{column}' }).panel
    expect(twice.get('.rack-codes .muted').text()).toBe('4 locations · 2 given twice')
    expect(twice.findAll('td.twice')).toHaveLength(4)

    const wrong = editorWith({ type: 'pallet', code_pattern: '{row}' }).panel
    expect(wrong.get('.rack-codes .error').text()).toMatch(/^unknown part \{row\}/)
  })
})
