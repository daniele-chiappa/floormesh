import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { IdentitySourceInfo, TeamInfo, UserInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'

import AdminUsersPage from '../AdminUsersPage.vue'
import source from '../AdminUsersPage.vue?raw'

const admin = {
  id: 'u1',
  username: 'admin',
  display_name: 'Admin',
  email: null,
  is_admin: true,
  can_create_maps: true,
  can_create_views: true,
  can_manage_alarms: true,
  can_manage_connectors: true,
  can_manage_integrations: true,
  can_manage_people: false,
  password_change_required: false,
  has_password: true,
  locale: null,
  agent: false,
  teams: [],
}

function user(id: string, username: string, fields: Partial<UserInfo> = {}): UserInfo {
  return {
    id,
    username,
    email: null,
    display_name: username,
    is_admin: false,
    is_active: true,
    has_password: true,
    password_change_required: false,
    identity_providers: [],
    is_service: false,
    created_at: '2026-10-01T08:00:00Z',
    last_login_at: null,
    teams: [],
    ...fields,
  }
}

const editors: TeamInfo = {
  id: 't1',
  name: 'Editors',
  description: 'Edit everything',
  access: 'write',
  includes_all: true,
  permissions: ['maps:create', 'views:create'],
  members: [{ id: 'u2', username: 'ada', display_name: 'Ada' }],
  resources: [],
}

const intranet: IdentitySourceInfo = {
  name: 'intranet',
  kind: 'jwt',
  label: 'Intranet',
  groups_claim: 'groups',
  group_teams: { 'floormesh-editors': ['Editors'], 'floormesh-night': ['Night shift'] },
  admin_groups: ['floormesh-admins'],
  missing_teams: ['Night shift'],
}

type Call = [string, RequestInit | undefined]

function serve(users: UserInfo[], teams: TeamInfo[], sources: IdentitySourceInfo[]) {
  const fetch = vi.fn<(url: string, init?: RequestInit) => Response>((url, init) => {
    const method = init?.method ?? 'GET'
    if (method !== 'GET') return Response.json(teams[0] ?? {})
    if (url.endsWith('/api/users')) return Response.json(users)
    if (url.endsWith('/api/teams')) return Response.json(teams)
    if (url.endsWith('/api/identity-sources')) return Response.json(sources)
    if (url.endsWith('/api/maps'))
      return Response.json([{ id: 'm1', slug: 'hall', title: 'Hall', visibility: 'workspace' }])
    if (url.endsWith('/api/views'))
      return Response.json([
        { id: 'v1', slug: 'agv', title: 'AGV', visibility: 'workspace' },
        { id: 'v2', slug: 'wallboard', title: 'Wallboard', visibility: 'workspace' },
        { id: 'v3', slug: 'safety-people', title: 'Safety', visibility: 'workspace' },
      ])
    return Response.json([])
  })
  vi.stubGlobal('fetch', (url: string, init?: RequestInit) => Promise.resolve(fetch(url, init)))
  return fetch
}

function sent(fetch: ReturnType<typeof serve>, method: string): Call[] {
  return fetch.mock.calls.filter(([, init]) => init?.method === method) as Call[]
}

describe('the users and teams page', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => vi.unstubAllGlobals())

  it('lists people with how they sign in, and deactivates one', async () => {
    const fetch = serve(
      [
        user('u1', 'admin', { is_admin: true }),
        user('u2', 'ada', {
          has_password: false,
          identity_providers: ['intranet'],
          teams: [{ id: 't1', name: 'Editors' }],
        }),
        user('s1', 'token-wallboard', { is_service: true }),
      ],
      [editors],
      [intranet],
    )
    useSession().user = admin
    const wrapper = mount(AdminUsersPage)
    await flushPromises()

    const ada = wrapper.get('[data-user=ada]')
    expect(ada.text()).toContain('intranet')
    expect(ada.text()).toContain('Editors')
    expect(ada.text()).not.toContain('Set password') // no password of FloorMesh's
    expect(wrapper.find('[data-user=token-wallboard]').exists()).toBe(false) // the tokens page's

    const deactivate = ada.findAll('button').find((b) => b.text() === 'Deactivate')!
    await deactivate.trigger('click')
    await flushPromises()
    const [url, init] = sent(fetch, 'PATCH')[0]!
    expect(url).toBe('/api/users/u2')
    expect(JSON.parse(String(init!.body))).toEqual({ is_active: false })
  })

  it('edits a team: its access, its resources and its permissions', async () => {
    const fetch = serve([user('u1', 'admin', { is_admin: true })], [editors], [])
    useSession().user = admin
    const wrapper = mount(AdminUsersPage)
    await flushPromises()

    const team = wrapper.get('[data-team=Editors]')
    expect(team.text()).toContain('write on every map and view')
    await team
      .findAll('button')
      .find((b) => b.text() === 'Edit')!
      .trigger('click')
    await wrapper.get('select[name=team-access]').setValue('read')
    await wrapper.get('input[name=team-all]').setValue(false)
    await wrapper.get('input[value="view:v1"]').setValue(true)
    await wrapper.get('input[value="maps:create"]').setValue(false)
    await wrapper.get('form.edit').trigger('submit')
    await flushPromises()

    const [url, init] = sent(fetch, 'PATCH')[0]!
    expect(url).toBe('/api/teams/t1')
    expect(JSON.parse(String(init!.body))).toMatchObject({
      access: 'read',
      includes_all: false,
      permissions: ['views:create'],
    })
    expect(sent(fetch, 'PUT').map(([u]) => u)).toEqual(['/api/teams/t1/resources/view/v1'])
  })

  it('shows the groups that make teams, read-only, and the teams that do not exist', async () => {
    serve([user('u1', 'admin', { is_admin: true })], [editors], [intranet])
    useSession().user = admin
    const wrapper = mount(AdminUsersPage)
    await flushPromises()

    const source = wrapper.get('[data-source=intranet]')
    expect(source.text()).toContain('token issuer · Intranet')
    expect(source.text()).toContain('Night shift (no such team)')
    expect(source.text()).toContain('administrators')
    expect(wrapper.get('[data-team=Editors]').text()).toContain('intranet: floormesh-editors')
    expect(source.find('input').exists()).toBe(false)
  })

  it('is for administrators', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json([])))
    useSession().user = { ...admin, is_admin: false }
    const wrapper = mount(AdminUsersPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Instance administrators manage users and teams.')
  })
})

describe("a team's maps and views", () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  async function editing() {
    const own = {
      ...editors,
      includes_all: false,
      resources: [{ type: 'view' as const, id: 'v3' }],
    }
    serve([user('u1', 'admin', { is_admin: true })], [own], [])
    useSession().user = admin
    const wrapper = mount(AdminUsersPage)
    await flushPromises()
    await wrapper
      .get('[data-team=Editors]')
      .findAll('button')
      .find((b) => b.text() === 'Edit')!
      .trigger('click')
    return wrapper
  }

  const listed = (wrapper: Awaited<ReturnType<typeof editing>>, kind: string) =>
    wrapper.findAll(`[data-resources=${kind}] label`).map((l) => l.text().replace(/\s+/g, ' '))

  it('are found by name or id, in two groups, those it has first', async () => {
    const wrapper = await editing()
    expect(listed(wrapper, 'map')).toEqual(['Hall hall'])
    expect(listed(wrapper, 'view')).toEqual([
      'Safety safety-people',
      'AGV agv',
      'Wallboard wallboard',
    ])
    expect(wrapper.get('[data-resources=view] legend').text()).toContain('1 of 3 chosen')
    await wrapper.get('input[name=team-resources-search]').setValue('wall')
    expect(listed(wrapper, 'view')).toEqual(['Wallboard wallboard'])
    expect(wrapper.get('[data-resources=map]').text()).toContain('None by that name.')
  })

  it('speak Italian', async () => {
    const wrapper = await editing()
    setLocale('it', false)
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Utenti e team')
    expect(wrapper.get('[data-resources=view] legend').text()).toContain('1 su 3 scelte')
    expect(wrapper.get('select[name=team-access] option').text()).toBe('lettura')
  })

  it('fit a screen 320 px wide, and at 200% (WCAG 1.4.10, 2.5.8)', () => {
    const narrow = '(max-width: 48rem)'
    expect(declarationsOf(source, '.users tr', narrow).display).toBe('block')
    expect(declarationsOf(source, '.team header', narrow)['flex-wrap']).toBe('wrap')
    expect(declarationsOf(source, '.row-actions')['flex-wrap']).toBe('wrap')
    expect(declarationsOf(source, '.members button')['min-height']).toBe('24px')
    expect(declarationsOf(source, '.members button')['min-width']).toBe('24px')
  })
})
