import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ResolvedWidget, WidgetDraft } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { blankSample, editable } from '@/lib/widget-spec'
import WidgetTemplatesEditor from '../widgets/WidgetTemplatesEditor.vue'

const RESOLVED: ResolvedWidget = {
  widget: 'bin',
  states: [],
  events: [],
  parts: {},
  view2d: {
    icon: 'icon.svg',
    size: [1, 1],
    rotate: true,
    trail: 0,
    opacity: 1,
    badge: null,
    route: [],
    route_floors: [],
  },
  view3d: { model: null, rotation_offset: 0, fallback: null, bindings: {}, slots: null },
  templates: {},
  auto_open: null,
  actions: [],
  interaction: null,
  severity: null,
}

vi.mock('@/api/widgets', () => ({
  draftFileUrl: (id: string, name: string) => `/api/widgets/${id}/draft/files/${name}`,
  previewWidget: vi.fn<() => Promise<{ resolved: ResolvedWidget }>>(() =>
    Promise.resolve({ resolved: RESOLVED }),
  ),
}))

const FILES: Record<string, string> = {
  'popup.html': '<h3>{{id}}: {{attributes.fill}} %</h3>',
  'spare.html': '<p>unused</p>',
}

function draft(): WidgetDraft {
  return {
    widget: 'bin',
    version: { number: 1, status: 'draft', revision: 1, created_at: '', published_at: null },
    spec: {},
    files: ['icon.svg', 'popup.html', 'spare.html', 'badge.svg'].map((name) => ({
      name,
      size: 10,
      sha256: '0',
      content_type: 'text/plain',
    })),
    problems: [],
    etag: '1.1',
  }
}

function mountEditor(pending: Record<string, Blob> = {}) {
  const spec = editable({
    id: 'bin',
    attributes_schema: { fill: 'number' },
    base: {
      view2d: { icon: 'icon.svg', size: [1, 1], badge: 'badge.svg' },
      templates: { popup: 'popup.html' },
    },
  })
  const sample = { ...blankSample(), attributes: { fill: '95' } }
  return mount(WidgetTemplatesEditor, {
    props: { widgetId: 'bin', draft: draft(), spec, sample, pending },
  })
}

describe('the templates and files of a widget draft', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn<(url: string) => Promise<Response>>((url) =>
        Promise.resolve(new Response(FILES[url.split('/').pop()!.split('?')[0]!] ?? '')),
      ),
    )
  })
  afterEach(() => vi.unstubAllGlobals())

  it('list templates with where they are used, and preview them on the sample', async () => {
    const wrapper = mountEditor()
    await flushPromises()

    expect(wrapper.get('[data-template="popup.html"]').text()).toContain('popup')
    expect(wrapper.get('[data-template="spare.html"]').text()).toContain('not used')
    expect(wrapper.get('[data-file="badge.svg"]').text()).toContain('badge')
    expect(wrapper.get('textarea').element.value).toBe(FILES['popup.html'])
    expect(wrapper.get('.rendered').html()).toContain('<h3>preview: 95 %</h3>')
  })

  it('send edits as files, sanitized in the preview', async () => {
    const wrapper = mountEditor()
    await flushPromises()

    await wrapper
      .get('textarea')
      .setValue('<p>{{status}}</p><script>x()</script><button>b</button>')

    const [name, data] = (wrapper.emitted('file') as [string, Blob][])[0]!
    expect(name).toBe('popup.html')
    expect(await data.text()).toContain('<script>')
    const html = wrapper.get('.rendered').html()
    expect(html).not.toContain('script')
    expect(html).not.toContain('<button')
  })

  it('create templates and delete only unused saved files', async () => {
    const wrapper = mountEditor()
    await flushPromises()

    await wrapper.get('input[name=new-template]').setValue('popup-full')
    await wrapper.get('form.new').trigger('submit')
    expect((wrapper.emitted('file') as [string, Blob][])[0]![0]).toBe('popup-full.html')

    expect(wrapper.find('[data-file="icon.svg"] button').exists()).toBe(false)
    await wrapper.get('[data-file="badge.svg"] button').trigger('click')
    expect(wrapper.emitted('delete')).toEqual([['badge.svg']])
  })
})

describe('the templates and files of a widget draft, in Italian', () => {
  beforeEach(() => {
    vi.stubGlobal(
      'fetch',
      vi.fn<(url: string) => Promise<Response>>((url) =>
        Promise.resolve(new Response(FILES[url.split('/').pop()!.split('?')[0]!] ?? '')),
      ),
    )
  })
  afterEach(() => {
    setLocale('en', false)
    vi.unstubAllGlobals()
  })

  it('say where files are used, and keep Mustache as code', async () => {
    setLocale('it', false)
    const wrapper = mountEditor()
    await flushPromises()

    expect(wrapper.get('[data-template="popup.html"] small').text()).toBe('finestra')
    expect(wrapper.get('[data-template="spare.html"] small').text()).toBe('non usato')
    expect(wrapper.get('[data-file="badge.svg"] small').text()).toBe('10 byte · contrassegno')
    expect(wrapper.get('[data-file="badge.svg"] button').attributes('aria-label')).toBe(
      'Elimina badge.svg',
    )
    expect(wrapper.findAll('.hint code').map((c) => c.text())).toEqual([
      '{{id}}',
      '{{attributes.battery}}',
      '{{#attributes.load}}…{{/attributes.load}}',
    ])
    expect(wrapper.get('.hint').text()).toContain(
      '. I valori vengono scritti come testo, e il risultato è ripulito',
    )
  })
})
