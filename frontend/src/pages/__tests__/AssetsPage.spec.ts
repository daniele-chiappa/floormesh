import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ShellSummary } from '@floormesh/contracts'
import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import { useSession } from '@/stores/session'

import AssetsPage from '../AssetsPage.vue'
import source from '../AssetsPage.vue?raw'

const admin = {
  id: 'u1',
  username: 'admin',
  display_name: 'Admin',
  email: null,
  is_admin: true,
  can_create_maps: true,
  can_create_views: true,
  can_manage_alarms: true,
  can_manage_connectors: false,
  can_manage_integrations: false,
  can_manage_people: false,
  password_change_required: false,
  has_password: true,
  locale: null,
  agent: false,
  teams: [],
}

const press: ShellSummary = {
  id: 'urn:example:aas:press-1',
  id_short: 'Press1',
  global_asset_id: 'urn:example:asset:press-1',
  source: 'upload',
  submodels: [
    { id: 'urn:sm:1', id_short: 'Nameplate', semantic_id: null },
    { id: 'urn:sm:2', id_short: 'TechnicalData', semantic_id: null },
  ],
  files: [{ path: '/aasx/docs/manual.pdf', content_type: 'application/pdf', size: 20 }],
  entities: ['press-1'],
  updated_at: '2026-10-07T08:00:00Z',
}

describe('the Assets page', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('lists shells, imports a package and deletes a shell', async () => {
    let listed: ShellSummary[] = []
    const fetch = vi.fn<(url: string, init?: RequestInit) => Response>((url, init) => {
      const method = init?.method ?? 'GET'
      if (method === 'POST') {
        listed = [press]
        return Response.json([press], { status: 201 })
      }
      if (method === 'DELETE') {
        listed = []
        return new Response(null, { status: 204 })
      }
      return Response.json(listed)
    })
    vi.stubGlobal('fetch', fetch)
    vi.stubGlobal('confirm', () => true)
    useSession().user = admin
    const wrapper = mount(AssetsPage)
    await flushPromises()
    expect(wrapper.text()).toContain('No shell yet.')

    const input = wrapper.get('input[name=aasx-file]')
    const file = new File([new Uint8Array([80, 75, 3, 4])], 'press-1.aasx')
    Object.defineProperty(input.element, 'files', { value: [file] })
    await input.trigger('change')
    await flushPromises()

    const [url, init] = fetch.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(url).toBe('/api/aas/shells')
    expect((init!.headers as Record<string, string>)['content-type']).toBe(
      'application/asset-administration-shell-package+xml',
    )
    expect(init!.body).toBe(file)
    expect(wrapper.get('[role=status]').text()).toBe('press-1.aasx: shell Press1 imported.')
    const row = wrapper.get('[data-shell="urn:example:aas:press-1"]')
    expect(row.text()).toContain('press-1')
    expect(row.text().replace(/\s+/g, ' ')).toContain('Nameplate, TechnicalData · 1 file')
    expect(row.text()).toContain('imported')

    await row.get('button.danger').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.some(([u, i]) => i?.method === 'DELETE' && u === '/api/aas/shells/dXJuOmV4YW1wbGU6YWFzOnByZXNzLTE')).toBe(true) // prettier-ignore
    expect(wrapper.text()).toContain('No shell yet.')
  })

  it('is for instance administrators', async () => {
    vi.stubGlobal('fetch', vi.fn())
    useSession().user = { ...admin, is_admin: false }
    const wrapper = mount(AssetsPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Instance administrators manage asset shells.')
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const twin: ShellSummary = {
      ...press,
      id: 'urn:example:aas:mill-2',
      id_short: 'Mill2',
      source: 'connector:twins',
      files: [press.files[0]!, press.files[0]!],
      entities: [],
    }
    const press2: ShellSummary = { ...press, id: 'urn:example:aas:press-2', id_short: 'Press2' }
    let listed = [twin]
    vi.stubGlobal(
      'fetch',
      vi.fn<(url: string, init?: RequestInit) => Response>((_url, init) => {
        if (init?.method === 'POST') {
          listed = [press, press2, twin]
          return Response.json([press, press2], { status: 201 })
        }
        return Response.json(listed)
      }),
    )
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    useSession().user = admin
    const wrapper = mount(AssetsPage)
    await flushPromises()

    const row = wrapper.get('[data-shell="urn:example:aas:mill-2"]')
    const cells = row.findAll('td')
    expect({
      title: wrapper.get('h1').text(),
      intro: wrapper.get('.intro').text(),
      import: wrapper.get('label.import').text(),
      entities: cells[2]!.text(),
      files: cells[3]!.text().replace(/\s+/g, ' '),
      from: cells[4]!.text(),
      named: cells[3]!.attributes('data-label'),
      delete: cells[5]!.text(),
    }).toEqual({
      title: 'Asset',
      intro: expect.stringContaining("dell'entità il cui attributo asset_id è l'id globale"),
      import: 'Importa un pacchetto AASX',
      entities: 'ancora nessuna',
      files: 'Nameplate, TechnicalData · 2 file',
      from: expect.stringMatching(/^connettore twins · /),
      named: 'Sottomodelli',
      delete: 'Elimina',
    })
    await row.get('button.danger').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      'Eliminare la shell Mill2? Il suo connettore la leggerà di nuovo.',
    )
    confirm.mockRestore()

    const input = wrapper.get('input[name=aasx-file]')
    const file = new File([new Uint8Array([80, 75, 3, 4])], 'press-1.aasx')
    Object.defineProperty(input.element, 'files', { value: [file] })
    await input.trigger('change')
    await flushPromises()
    expect(wrapper.get('[role=status]').text()).toBe(
      'press-1.aasx: shell Press1, Press2 importate.',
    )
    expect(wrapper.get('[data-shell="urn:example:aas:press-1"]').text()).toContain('importata')
  })

  it('says so in Italian to whoever is not an administrator', async () => {
    setLocale('it', false)
    vi.stubGlobal('fetch', vi.fn())
    useSession().user = { ...admin, is_admin: false }
    const wrapper = mount(AssetsPage)
    await flushPromises()
    expect(wrapper.get('.card').text()).toBe(
      "Le shell degli asset le gestiscono gli amministratori dell'istanza.",
    )
  })

  it('keeps its targets 24 px tall and fits a screen 320 px wide (WCAG 2.5.8, 1.4.10)', () => {
    for (const target of ['button', "input[type='file']"]) {
      expect({ [target]: declarationsOf(source, target)['min-height'] }).toEqual({
        [target]: '24px',
      })
    }
    expect(declarationsOf(source, '.assets')['overflow-wrap']).toBe('anywhere')
    expect(declarationsOf(source, '.import')['flex-wrap']).toBe('wrap')
    expect(declarationsOf(source, "input[type='file']")['max-width']).toBe('100%')
    // A shell's cells one under the other, each named by its column.
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 48rem)')
    expect(narrow('.list-table td').display).toBe('block')
    expect(narrow('.list-table td[data-label]::before').content).toMatch(/^attr\(data-label\)/)
    expect(narrow('.id')['max-width']).toBe('100%')
  })
})
