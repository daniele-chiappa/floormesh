import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import type { ApiTokenInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'

import TokensPage from '../TokensPage.vue'
import source from '../TokensPage.vue?raw'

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

const token: ApiTokenInfo = {
  id: 't1',
  name: 'Wallboard hall A',
  prefix: 'fmt_AbCd1234',
  access: 'read',
  includes_all: false,
  resources: [{ type: 'view', id: 'v1' }],
  permissions: [],
  account: { id: 's1', username: 'token-wallboard-hall-a', display_name: 'Wallboard hall A' },
  created_by: { id: 'u1', username: 'admin', display_name: 'Admin' },
  created_at: '2026-09-29T08:00:00Z',
  expires_at: null,
  last_used_at: null,
  revoked_at: null,
}

describe('the API tokens page', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('makes a token on one view, shows its secret once, and revokes it', async () => {
    const listed: ApiTokenInfo[] = []
    const fetch = vi.fn<(url: string, init?: RequestInit) => Response>((url, init) => {
      const method = init?.method ?? 'GET'
      if (url.endsWith('/api/views'))
        return Response.json([
          { id: 'v1', slug: 'logistics-agv', title: 'Logistics AGV', visibility: 'workspace' },
        ])
      if (url.endsWith('/api/maps')) return Response.json([])
      if (url.endsWith('/api/tokens') && method === 'POST') {
        listed.push(token)
        return Response.json({ token, secret: 'fmt_AbCd1234-the-rest' }, { status: 201 })
      }
      if (method === 'DELETE') {
        listed[0] = { ...token, revoked_at: '2026-09-29T09:00:00Z' }
        return Response.json(listed[0])
      }
      return Response.json(listed)
    })
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => Promise.resolve(fetch(url, init)))
    vi.stubGlobal('confirm', () => true)
    useSession().user = admin
    const wrapper = mount(TokensPage)
    await flushPromises()

    expect(wrapper.text()).toContain('No token yet.')
    await wrapper.get('input[name=token-name]').setValue('Wallboard hall A')
    await wrapper.get('input[value="view:v1"]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const [, init] = fetch.mock.calls.find(([, i]) => i?.method === 'POST')!
    const body = JSON.parse(String(init!.body))
    expect(body).toMatchObject({
      name: 'Wallboard hall A',
      access: 'read',
      includes_all: false,
      resources: [{ type: 'view', id: 'v1' }],
      permissions: [],
    })
    const days = (Date.parse(body.expires_at) - Date.now()) / 86_400_000
    expect(Math.round(days)).toBe(90)
    expect(wrapper.get('[data-secret]').text()).toBe('fmt_AbCd1234-the-rest')
    expect(wrapper.text()).toContain('read on Logistics AGV')

    await wrapper.get('button.danger').trigger('click')
    await flushPromises()
    expect(
      fetch.mock.calls.some(([u, i]) => u.endsWith('/api/tokens/t1') && i?.method === 'DELETE'),
    ).toBe(true)
    expect(wrapper.text()).toContain('revoked')
    expect(wrapper.find('button.danger').exists()).toBe(false)
  })

  it('is for administrators', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json([])))
    useSession().user = { ...admin, is_admin: false }
    const wrapper = mount(TokensPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Instance administrators manage API tokens.')
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const expired = { ...token, id: 't2', name: 'Old', expires_at: '2020-01-01T00:00:00Z' }
    vi.stubGlobal('fetch', (url: string) =>
      Promise.resolve(
        url.endsWith('/api/views')
          ? Response.json([
              { id: 'v1', slug: 'logistics-agv', title: 'Logistics AGV', visibility: 'workspace' },
            ])
          : url.endsWith('/api/maps')
            ? Response.json([])
            : Response.json([token, expired]),
      ),
    )
    const confirm = vi.fn<(message?: string) => boolean>(() => false)
    vi.stubGlobal('confirm', confirm)
    useSession().user = admin
    const wrapper = mount(TokensPage)
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Token API')
    expect(wrapper.get('.intro').text()).toContain(
      'mandalo come Authorization: Bearer … alla REST API, a GraphQL e al WebSocket.',
    )
    expect(wrapper.get('.intro code').text()).toBe('Authorization: Bearer …')
    const cells = wrapper.findAll('tbody tr')[0]!.findAll('td')
    expect(cells.map((td) => td.text())).toEqual([
      'Wallboard hall A · fmt_AbCd1234…',
      'lettura su Logistics AGV',
      `${new Date(token.created_at).toLocaleDateString('it')} · admin`,
      '—',
      'fino alla revoca',
      'Revoca',
    ])
    expect(cells.map((td) => td.attributes('data-label') ?? null)).toEqual([
      'Token',
      'Cosa può fare',
      'Creato',
      'Ultimo uso',
      'Validità',
      null,
    ])
    expect(wrapper.findAll('tbody tr')[1]!.text()).toContain('scaduto')
    expect(wrapper.findAll('select option').map((o) => o.text())).toEqual([
      'lettura',
      'modifica',
      '30 giorni',
      '90 giorni',
      '1 anno',
      'senza scadenza (fino alla revoca)',
    ])
    expect(wrapper.get('input[name=token-name]').attributes('placeholder')).toBe(
      'Tabellone capannone A',
    )
    expect(wrapper.get('input[value="view:v1"]').element.parentElement!.textContent).toMatch(
      /^\s*vista Logistics AGV · logistics-agv$/,
    )
    expect(wrapper.get('button[type=submit]').text()).toBe('Crea il token')

    await wrapper.get('button.danger').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      'Revocare «Wallboard hall A»? Ciò che lo usa smette di funzionare, per sempre.',
    )
  })

  it('keeps its targets 24 px tall and fits a screen 320 px wide (WCAG 2.5.8, 1.4.10)', () => {
    // Buttons, and the labels a checkbox is in: the label is the checkbox's target.
    expect(declarationsOf(source, 'button')['min-height']).toBe('24px')
    expect(declarationsOf(source, 'fieldset label')['min-height']).toBe('24px')
    expect(declarationsOf(source, '.tokens')['overflow-wrap']).toBe('anywhere')
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 40rem)')
    for (const part of ['.token-list', '.token-list tbody', '.token-list tr', '.token-list td']) {
      expect({ [part]: narrow(part).display }).toEqual({ [part]: 'block' })
    }
    expect(narrow('.token-list thead').position).toBe('absolute')
  })
})
