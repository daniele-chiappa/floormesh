import { mount, type DOMWrapper } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import LayersPanel from '../editor/LayersPanel.vue'
import { setLocale } from '@/i18n'

function panel(sketchLayers: { name: string; count: number }[]) {
  return mount(LayersPanel, {
    props: {
      drawingLayers: [{ name: 'A-WALL', count: 12 }],
      drawingSources: [],
      hiddenSources: new Set<string>(),
      drawingsOpacity: 0.5,
      sketchLayers,
      hiddenDrawings: new Set<string>(),
      hiddenSketch: new Set<string>(),
      lockedSketch: new Set(['walls']),
      snapToDrawings: true,
      hidden: [],
      busy: false,
    },
  })
}

/** A row's words: its name, its id when it has a name, its count (the panel spaces them). */
const words = (row: DOMWrapper<Element>) =>
  [...row.find('label').element.childNodes]
    .filter((node) => node.nodeType !== Node.COMMENT_NODE)
    .map((node) => node.textContent?.trim())
    .filter(Boolean)

const LAYERS = [
  { name: 'walls', count: 4 },
  { name: 'zone:danger', count: 1 },
  { name: 'cad-imports', count: 2 },
]

describe('the Sketch panel’s layers (ADR-0074)', () => {
  afterEach(() => setLocale('en', false))

  it('names the layers new shapes are drawn on, their id beside; any other by its id', async () => {
    const wrapper = panel(LAYERS)
    const row = (name: string) => wrapper.find(`li[data-layer="${name}"]`)

    expect(words(row('walls'))).toEqual(['Walls', 'walls', '4'])
    expect(row('walls').find('code.id').text()).toBe('walls')
    expect(words(row('zone:danger'))).toEqual(['Zone: danger', 'zone:danger', '1'])
    expect(words(row('cad-imports'))).toEqual(['cad-imports', '2'])
    expect(row('cad-imports').find('code.id').exists()).toBe(false)
    expect(row('walls').find('input').attributes('aria-label')).toBe('Show Walls')
    expect(row('walls').find('button').attributes('title')).toBe('Unlock Walls')
    expect(row('cad-imports').find('input').attributes('aria-label')).toBe('Show cad-imports')

    await row('zone:danger').find('input').trigger('change')
    await row('walls').find('button').trigger('click')
    expect(wrapper.emitted('toggleSketch')).toEqual([['zone:danger']])
    expect(wrapper.emitted('toggleLock')).toEqual([['walls']])
  })

  it('names them in Italian, and leaves a drawing’s layers as the drawing has them', () => {
    setLocale('it', false)
    const wrapper = panel(LAYERS)
    const row = (name: string) => wrapper.find(`li[data-layer="${name}"]`)

    expect(words(row('walls'))).toEqual(['Muri', 'walls', '4'])
    expect(words(row('zone:danger'))).toEqual(['Zona: pericolo', 'zone:danger', '1'])
    expect(row('walls').find('input').attributes('aria-label')).toBe('Mostra Muri')
    expect(row('walls').find('button').text()).toBe('blocca Muri')
    expect(wrapper.find('h2').text()).toBe('Sketch')
    expect(wrapper.text()).toContain('A-WALL')
  })
})
