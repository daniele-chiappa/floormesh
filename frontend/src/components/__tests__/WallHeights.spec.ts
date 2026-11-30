import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { History, SketchModel, type EditorController } from '@floormesh/engine/editor'
import WallHeights from '../editor/WallHeights.vue'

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
            [10, 0],
            [10, 5],
          ],
        },
        properties: { layer: 'walls', generator: 'wall', id: 'w', ...properties },
      },
    ],
  })
  const history = new History(document)
  const editor = { history, document, wallHeight: () => 3.5 } as unknown as EditorController
  const panel = mount(WallHeights, { props: { editor, item: document.get('w')! } })
  return { document, history, panel }
}

describe('a wall’s heights by segment (iteration 19)', () => {
  it('list its segments, a blank one as high as the wall', () => {
    const { panel } = editorWith({ heights: [null, 4.5] })
    const input = (n: number) =>
      panel.get(`input[name=prop-heights-${n}]`).element as HTMLInputElement

    expect(panel.findAll('.segment').map((s) => s.text())).toEqual(['1 · 10.00 m', '2 · 5.00 m'])
    expect([input(0).value, input(0).placeholder]).toEqual(['', '3.5'])
    expect(input(1).value).toBe('4.5')
  })

  it('say a segment’s own height, and drop it when blank', async () => {
    const { document, history, panel } = editorWith({})

    const type = async (value: string) => {
      await panel.get('input[name=prop-heights-1]').setValue(value) // typed, then left
      await panel.setProps({ item: document.get('w')! })
    }

    await type('4.2')
    expect(document.get('w')!.properties.heights).toEqual([null, 4.2])
    await type('4.20') // the same: nothing to undo
    await type('')
    expect(document.get('w')!.properties).not.toHaveProperty('heights')
    history.undo()
    expect(document.get('w')!.properties.heights).toEqual([null, 4.2])
  })
})
