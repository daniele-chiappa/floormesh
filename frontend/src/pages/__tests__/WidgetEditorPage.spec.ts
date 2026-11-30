import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { fetchCatalog, putSpec } from '@/api/widgets'
import { setLocale } from '@/i18n'
import WidgetEditorPage from '@/pages/WidgetEditorPage.vue'
import type { WidgetDraft } from '@floormesh/contracts'

const ICON = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect/></svg>'

function draft(problems: string[] = []): WidgetDraft {
  return {
    widget: 'bin',
    version: { number: 2, status: 'draft', revision: 3, created_at: '', published_at: null },
    spec: {
      id: 'bin',
      name: 'Bin',
      version: '0.1.0',
      match: { kind: 'bin' },
      parts: ['body'],
      base: { view2d: { icon: 'icon.svg', size: [1, 1] } },
    },
    files: [{ name: 'icon.svg', size: 1, sha256: '0', content_type: 'image/svg+xml' }],
    problems,
    etag: '2.3',
  }
}

vi.mock('@/api/widgets', () => ({
  fetchCatalog: vi.fn<() => Promise<unknown>>(async () => ({
    can_manage: true,
    widgets: [{ id: 'bin', system: false, custom: true }],
  })),
  fetchDraft: vi.fn<() => Promise<WidgetDraft>>(async () => draft()),
  putSpec: vi.fn<() => Promise<WidgetDraft>>(async () => draft()),
  putFile: vi.fn<() => Promise<WidgetDraft>>(async () => draft()),
  deleteFile: vi.fn<() => Promise<WidgetDraft>>(async () => draft()),
  publishWidget: vi.fn<() => Promise<unknown>>(async () => ({ published: 2 })),
  draftFileUrl: (id: string, name: string) => `/api/widgets/${id}/draft/files/${name}`,
}))

async function page(id = 'bin') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/widgets', name: 'widgets', component: { template: '<p />' } },
      { path: '/widgets/:id/edit', name: 'widget-edit', component: WidgetEditorPage },
    ],
  })
  await router.push(`/widgets/${id}/edit`)
  const wrapper = mount(WidgetEditorPage, {
    attachTo: document.body,
    global: {
      plugins: [router],
      stubs: {
        WidgetIconEditor: true,
        WidgetRulesEditor: true,
        WidgetSimulator: true,
        WidgetTemplatesEditor: true,
      },
    },
  })
  await flushPromises()
  return wrapper
}

beforeEach(() => {
  vi.stubGlobal(
    'fetch',
    vi.fn<() => Promise<Response>>(
      async () => new Response(ICON, { headers: { 'content-type': 'image/svg+xml' } }),
    ),
  )
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
  setLocale('en', false)
  document.body.innerHTML = ''
})

describe('the widget editor', () => {
  it('has tabs a keyboard moves between, each showing its panel', async () => {
    const wrapper = await page()
    const tabs = wrapper.findAll('[role=tablist] [role=tab]')
    expect(tabs.map((t) => t.text())).toEqual([
      'Definition',
      'Icon & parts',
      'States & events',
      'Templates & files',
      'YAML',
    ])
    expect(tabs.map((t) => t.attributes('aria-selected'))).toEqual([
      'true',
      'false',
      'false',
      'false',
      'false',
    ])
    expect(tabs.map((t) => t.attributes('tabindex'))).toEqual(['0', '-1', '-1', '-1', '-1'])
    const panel = wrapper.get('[role=tabpanel]')
    expect(tabs.every((t) => t.attributes('aria-controls') === panel.attributes('id'))).toBe(true)
    expect(panel.attributes('aria-labelledby')).toBe(tabs[0]!.attributes('id'))
    expect(panel.find('form').exists()).toBe(true)

    await wrapper.get('[role=tablist]').trigger('keydown', { key: 'ArrowLeft' })
    expect(document.activeElement?.textContent?.trim()).toBe('YAML')
    expect(wrapper.get('[role=tabpanel]').attributes('aria-labelledby')).toBe('widget-tab-yaml')
    expect(wrapper.find('textarea[aria-label="Definition as YAML"]').exists()).toBe(true)

    await wrapper.get('[role=tablist]').trigger('keydown', { key: 'Home' })
    expect(document.activeElement?.getAttribute('data-tab')).toBe('form')
    expect(wrapper.get('[data-tab=form]').attributes('aria-selected')).toBe('true')
  })

  it('keeps its English for the acceptance suite', async () => {
    const wrapper = await page()
    expect(wrapper.text()).toContain('draft v2')
    expect(wrapper.get('[data-part=body] button').attributes('aria-label')).toBe('Remove body')
    await wrapper.get('input[name=name]').setValue('Big bin')
    expect(wrapper.text()).toContain('unsaved changes')
    await wrapper.findAll('.buttons button')[0]!.trigger('click')
    await flushPromises()
    expect(vi.mocked(putSpec)).toHaveBeenCalled()
    expect(wrapper.get('.notice').text()).toBe('Saved.')
  })
})

describe('the widget editor in Italian', () => {
  it('speaks Italian', async () => {
    setLocale('it', false)
    const wrapper = await page()
    expect(wrapper.findAll('[role=tab]').map((t) => t.text())).toEqual([
      'Definizione',
      'Icona e parti',
      'Stati ed eventi',
      'Modelli e file',
      'YAML',
    ])
    expect(wrapper.text()).toContain('bozza v2')
    expect(wrapper.findAll('legend').map((l) => l.text())).toEqual([
      'Generale',
      'Disegna',
      'Attributi',
      'Parti',
      'Aspetto',
      'Spostare a mano',
    ])
    expect(wrapper.get('.parts + .hint').text()).toBe(
      'Stati ed eventi ricolorano le parti; le forme dell’icona indicano la propria con data-part.',
    )
    expect(wrapper.get('select[name=badge] option').text()).toBe('nessuno')
    expect(wrapper.get('select[name=popup] option').text()).toBe('nessuna')
    const movable = wrapper.get('input[name=movable]').element.closest('label')
    expect(movable?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'Chi ha entities:move può piazzare o spostare le entità di questo widget',
    )
    expect(wrapper.get('[data-part=body] button').attributes('aria-label')).toBe('Rimuovi body')

    await wrapper.get('input[name=name]').setValue('Bidone')
    expect(wrapper.text()).toContain('modifiche non salvate')
    vi.mocked(putSpec).mockResolvedValueOnce(draft(['the icon has no part body']))
    await wrapper.findAll('.buttons button')[0]!.trigger('click')
    await flushPromises()
    expect(wrapper.get('.notice').text()).toBe('Salvato. La bozza non si può ancora pubblicare.')
    expect(wrapper.find('ul[aria-label="Problemi della bozza"]').exists()).toBe(true)
  })

  it('says a system widget is changed on the widgets’ page', async () => {
    setLocale('it', false)
    vi.mocked(fetchCatalog).mockResolvedValueOnce({
      can_manage: true,
      widgets: [{ id: 'switch', system: true, custom: false }],
    } as unknown as Awaited<ReturnType<typeof fetchCatalog>>)
    const wrapper = await page('switch')
    const said = wrapper.get('p[role=status]')
    expect(said.text()).toBe(
      'switch è un widget di sistema: qui non si cambia. Nella pagina dei widget sostituiscilo con uno tuo, oppure clonalo con un altro id, poi modifica quello.',
    )
    expect(said.get('a').attributes('href')).toBe('/widgets')
    expect(wrapper.find('[role=tablist]').exists()).toBe(false)
  })
})
