import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { WidgetDraft } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { partsIn } from '@/lib/svg-parts'
import { editable, type EditableSpec } from '@/lib/widget-spec'
import WidgetIconEditor from '../widgets/WidgetIconEditor.vue'

vi.mock('@/api/widgets', () => ({
  previewWidget: vi.fn<() => Promise<never>>(() => Promise.reject(new Error('no server'))),
  fetchGenerators: vi.fn<() => Promise<unknown[]>>(async () => [
    { name: 'box', title: 'Box', description: 'A box.', parts: ['body'], params: {} },
  ]),
}))

const ICON = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 60">
  <rect x="0" y="0" width="100" height="60" fill="#8a8f98"/>
  <rect x="10" y="10" width="80" height="40" fill="#c9ccd1"/>
</svg>`

function draft(): WidgetDraft {
  return {
    widget: 'bin',
    version: { number: 1, status: 'draft', revision: 3, created_at: '', published_at: null },
    spec: {},
    files: [{ name: 'icon.svg', size: 1, sha256: '0', content_type: 'image/svg+xml' }],
    problems: [],
    etag: '1.3',
  }
}

function spec(): EditableSpec {
  return editable({
    id: 'bin',
    parts: ['body'],
    base: { view2d: { icon: 'icon.svg', size: [1.2, 0.72] } },
  })
}

/** The payload of the `n`-th `event` (from the end when negative). */
function emitted<T>(wrapper: ReturnType<typeof editor>, event: string, n = -1): T {
  const all = (wrapper.emitted(event) ?? []) as T[][]
  return all[n < 0 ? all.length + n : n]![0]!
}

function editor(props: Partial<{ spec: EditableSpec; icon: string }> = {}) {
  return mount(WidgetIconEditor, {
    props: { widgetId: 'bin', draft: draft(), spec: spec(), icon: ICON, dirty: false, ...props },
  })
}

describe('the icon and parts of a widget draft', () => {
  it('put shapes in parts by clicking them, adding parts as needed', async () => {
    const wrapper = editor()
    await flushPromises()

    await wrapper.get('[data-shape="1"]').trigger('click')
    expect(wrapper.get('[aria-label="Selected shape"]').text()).toContain('Shape 2 (rect)')
    await wrapper.get('.assign button').trigger('click') // body

    const icon = emitted<string>(wrapper, 'icon', 0)
    expect(partsIn(icon)).toEqual(['body'])

    await wrapper.get('input[name=shape-new-part]').setValue('lid')
    await wrapper.get('input[name=shape-new-part]').trigger('keydown', { key: 'Enter' })
    expect(emitted<EditableSpec>(wrapper, 'spec').parts).toEqual(['body', 'lid'])
    expect(partsIn(emitted<string>(wrapper, 'icon'))).toEqual(['lid'])
  })

  it('warn about declared parts the icon does not use, and set base colours', async () => {
    const wrapper = editor()
    await flushPromises()

    expect(wrapper.text()).toContain('body is declared but no shape of the icon is in it')
    await wrapper.get('input[aria-label="Base colour of body"]').setValue('#ff0000')
    const next = emitted<EditableSpec>(wrapper, 'spec')
    expect(next.base.parts).toEqual({ body: { color: '#ff0000' } })
  })

  it('offer the icon proportions when the size stretches it', async () => {
    const square = spec()
    square.base.view2d.size = [1, 1]
    const wrapper = editor({ spec: square })
    await flushPromises()

    expect(wrapper.text()).toContain('it is stretched')
    await wrapper.get('.warning button').trigger('click')
    const next = emitted<EditableSpec>(wrapper, 'spec')
    expect(next.base.view2d.size).toEqual([1, 0.6])
    expect(editor().text()).not.toContain('it is stretched') // 1.2 × 0.72 keeps them
  })

  it('choose a model and a procedural one', async () => {
    const wrapper = editor()
    await flushPromises()
    const input = wrapper.get('input[name=model-file]')
    const file = new File([new Uint8Array([1, 2])], 'my bin.glb')
    Object.defineProperty(input.element, 'files', { value: [file] })

    await input.trigger('change')
    await wrapper.get('select[name=fallback]').setValue('box')

    expect(wrapper.emitted('file')).toEqual([['my-bin.glb', file]])
    expect(emitted<EditableSpec>(wrapper, 'spec', 0).base.view3d).toEqual({ model: 'my-bin.glb' })
    expect(emitted<EditableSpec>(wrapper, 'spec', 1).base.view3d).toEqual({
      fallback: { generator: 'box', params: {}, params_from: null, parts: null },
    })
  })
})

describe('the icon and parts of a widget draft, in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('write sizes with a decimal comma, and codes as they are', async () => {
    setLocale('it', false)
    const square = spec()
    square.base.view2d.size = [1, 1]
    const wrapper = editor({ spec: square })
    await flushPromises()

    expect(wrapper.get('.warning').text()).toContain("L'icona è disegnata 1 × 1 m: è deformata.")
    expect(wrapper.get('.warning button').text()).toBe('Rendila 1 × 0,6 m')
    expect(wrapper.text()).toContain("body è dichiarata, ma nessuna forma dell'icona ne fa parte.")
    expect(wrapper.findAll('.hint code').map((c) => c.text())).toEqual(['COLOR_0', '_PART'])
    await wrapper.get('[data-shape="1"]').trigger('click')
    expect(wrapper.get('[aria-label="Forma selezionata"]').text()).toContain(
      'Forma 2 (rect): nessuna parte',
    )
  })
})
