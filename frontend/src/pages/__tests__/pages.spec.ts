import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { currentLocale, setLocale } from '@/i18n'

import LoginPage from '../LoginPage.vue'
import SharePage from '../SharePage.vue'

type Handler = (url: string, init?: RequestInit) => Response

function serve(handler: Handler) {
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>((url, init) =>
    Promise.resolve(handler(url, init)),
  )
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function router(path: string) {
  const r = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', name: 'home', component: { template: '<p>home</p>' } },
      { path: '/login', name: 'login', component: LoginPage },
      { path: '/s/:token', name: 'share', component: SharePage },
      { path: '/v/:viewId', name: 'view', component: { template: '<p>view</p>' } },
    ],
  })
  void r.push(path)
  return r
}

const LiveMapStub = {
  name: 'LiveMap',
  props: ['target', 'layers', 'camera', 'loadScene', 'embed'],
  template: '<div class="live-map-stub" />',
}

describe('pages', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => vi.unstubAllGlobals())

  it('sign in, then go where the user was heading', async () => {
    const fetch = serve((url) =>
      url.endsWith('/login')
        ? Response.json({
            id: '1',
            username: 'viewer',
            display_name: 'Viewer',
            email: null,
            is_admin: false,
            can_create_maps: false,
            can_create_views: false,
            teams: [],
          })
        : Response.json({ login_field: 'username', providers: ['local'] }),
    )
    const r = router('/login?next=/v/wallboard')
    await r.isReady()
    const wrapper = mount(LoginPage, { global: { plugins: [r] } })

    await wrapper.get('input[name=identifier]').setValue('viewer')
    await wrapper.get('input[name=password]').setValue('segreta')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const login = fetch.mock.calls.find(([url]) => String(url).endsWith('/api/auth/login'))!
    expect(JSON.parse(String(login[1]!.body))).toEqual({
      identifier: 'viewer',
      password: 'segreta',
    })
    expect(r.currentRoute.value.fullPath).toBe('/v/wallboard')
  })

  it('reports a failed sign-in', async () => {
    serve(() => Response.json({ detail: 'wrong username or password' }, { status: 401 }))
    const r = router('/login')
    await r.isReady()
    const wrapper = mount(LoginPage, { global: { plugins: [r] } })

    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role=alert]').text()).toBe('wrong username or password')
  })

  it('offers the identity providers, and says why one sent the user back', async () => {
    serve(() => Response.json({}))
    const { useSession } = await import('@/stores/session')
    useSession().config = {
      login_field: 'username',
      providers: ['local'],
      identity_providers: [{ name: 'plant', label: 'Plant account' }],
      password_delegates: [],
      local_sign_in: 'everyone',
      trusted_origins: [],
    }
    const r = router('/login?next=/v/wallboard&sso_error=inactive')
    await r.isReady()
    const wrapper = mount(LoginPage, { global: { plugins: [r] } })

    const button = wrapper.get('a.provider')
    expect(button.text()).toBe('Sign in with Plant account')
    expect(button.attributes('href')).toBe('/api/auth/oidc/plant/start?next=%2Fv%2Fwallboard')
    expect(wrapper.get('[role=alert]').text()).toBe('This account is deactivated.')
    expect(wrapper.find('input[name=password]').exists()).toBe(true) // and a password still

    const elsewhere = router('/login?sso_error=whatever')
    await elsewhere.isReady()
    const again = mount(LoginPage, { global: { plugins: [elsewhere] } })
    expect(again.get('a.provider').attributes('href')).toBe('/api/auth/oidc/plant/start')
    expect(again.get('[role=alert]').text()).toContain('identity provider failed')
  })

  it('with an identity provider for everyone, the password is for administrators', async () => {
    serve(() => Response.json({}))
    const { useSession } = await import('@/stores/session')
    useSession().config = {
      login_field: 'username',
      providers: ['local'],
      identity_providers: [{ name: 'plant', label: 'Plant account' }],
      password_delegates: [],
      local_sign_in: 'administrators',
      trusted_origins: [],
    }
    const r = router('/login')
    await r.isReady()
    const wrapper = mount(LoginPage, { global: { plugins: [r] } })

    expect(wrapper.find('input[name=password]').exists()).toBe(false)
    await wrapper.get('button.link').trigger('click')
    expect(wrapper.find('input[name=password]').exists()).toBe(true)
    expect(wrapper.find('button.link').exists()).toBe(false)
  })

  it("an issuer's accounts sign in on the form, even with passwords for administrators", async () => {
    serve(() => Response.json({}))
    const { useSession } = await import('@/stores/session')
    useSession().config = {
      login_field: 'username',
      providers: ['local', 'intranet'],
      identity_providers: [],
      password_delegates: [{ name: 'intranet', label: 'Intranet' }],
      local_sign_in: 'administrators',
      trusted_origins: [],
    }
    const r = router('/login')
    await r.isReady()
    const wrapper = mount(LoginPage, { global: { plugins: [r] } })

    expect(wrapper.find('input[name=password]').exists()).toBe(true)
    expect(wrapper.find('button.link').exists()).toBe(false)
    expect(wrapper.get('.accounts').text()).toBe('With your Intranet account')

    useSession().config!.local_sign_in = 'everyone'
    const everyone = mount(LoginPage, { global: { plugins: [r] } })
    expect(everyone.get('.accounts').text()).toBe('With your Intranet account or a FloorMesh one')
  })

  it('a protected share link asks for its password, then shows the view', async () => {
    const shared = {
      title: 'Wallboard',
      maps: ['demo'],
      floors: ['A1'],
      mode: '2d',
      camera: null,
      layers: { show: [], hide: [] },
      embed: false,
    }
    serve((_url, init) => {
      const body = JSON.parse(String(init?.body ?? '{}')) as { password?: string }
      return body.password === 'wall-pass'
        ? Response.json(shared)
        : Response.json({ detail: 'wrong password', password_required: true }, { status: 401 })
    })
    const r = router('/s/tok?embed=1')
    await r.isReady()
    const wrapper = mount(SharePage, { global: { plugins: [r], stubs: { LiveMap: LiveMapStub } } })
    await flushPromises()

    expect(wrapper.find('.live-map-stub').exists()).toBe(false)
    await wrapper.get('input[name=password]').setValue('guess')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toBe('wrong password')

    await wrapper.get('input[name=password]').setValue('wall-pass')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const map = wrapper.getComponent(LiveMapStub)
    expect(map.props('target')).toEqual({ share: 'tok', password: 'wall-pass' })
    expect(map.props('embed')).toBe(true)
    expect(wrapper.find('h1').exists()).toBe(false) // embed: the map only
  })

  it('a dead share link says so', async () => {
    serve(() => Response.json({ detail: 'unknown or expired share link' }, { status: 404 }))
    const r = router('/s/nope')
    await r.isReady()
    const wrapper = mount(SharePage, { global: { plugins: [r], stubs: { LiveMap: LiveMapStub } } })
    await flushPromises()

    expect(wrapper.get('[role=alert]').text()).toContain('no longer active')
  })

  it('a share link speaks Italian', async () => {
    setLocale('it', false)
    try {
      serve(() =>
        Response.json({ detail: 'password required', password_required: true }, { status: 401 }),
      )
      const r = router('/s/tok')
      await r.isReady()
      const wrapper = mount(SharePage, {
        global: { plugins: [r], stubs: { LiveMap: LiveMapStub } },
      })
      await flushPromises()
      expect(wrapper.get('form p').text()).toBe('Questo link è protetto.')
      expect(wrapper.get('label').text()).toBe('Password')
      expect(wrapper.get('button[type=submit]').text()).toBe('Apri')

      serve(() => Response.json({ detail: 'unknown or expired share link' }, { status: 404 }))
      const dead = mount(SharePage, { global: { plugins: [r], stubs: { LiveMap: LiveMapStub } } })
      await flushPromises()
      expect(dead.get('[role=alert]').text()).toBe('Questo link non esiste o non è più attivo.')
    } finally {
      setLocale('en', false)
    }
  })
})

describe('the login page', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => {
    setLocale('en', false)
    localStorage.removeItem('floormesh.locale')
  })

  it('speaks the language chosen there, kept in the browser', async () => {
    const r = router('/login')
    await r.isReady()
    const wrapper = mount(LoginPage, { global: { plugins: [r] } })
    expect(wrapper.get('h1').text()).toBe('Sign in')

    await wrapper.get('select[name=locale]').setValue('it')
    expect(wrapper.get('h1').text()).toBe('Accedi')
    expect(wrapper.get('button[type=submit]').text()).toBe('Accedi')
    expect(localStorage.getItem('floormesh.locale')).toBe('it')
  })
})

describe('the account', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => vi.unstubAllGlobals())

  const someone = {
    id: '1',
    username: 'viewer',
    display_name: 'Viewer',
    email: null,
    is_admin: false,
    can_create_maps: false,
    can_create_views: false,
    can_manage_alarms: false,
    can_manage_connectors: false,
    can_manage_integrations: false,
    can_manage_people: false,
    password_change_required: false,
    has_password: true,
    locale: null,
    agent: false,
    teams: [],
  }

  it('one who must choose a new password goes nowhere else first', async () => {
    const { destination } = await import('@/router')
    const to = (name: string, fullPath: string, requiresAuth = true, query = {}) =>
      ({ name, fullPath, meta: { requiresAuth }, query }) as never
    const pending = { ...someone, password_change_required: true }

    expect(destination(to('view', '/v/wallboard'), null)).toEqual({
      name: 'login',
      query: { next: '/v/wallboard' },
    })
    expect(destination(to('view', '/v/wallboard'), pending)).toEqual({
      name: 'account',
      query: { next: '/v/wallboard' },
    })
    expect(destination(to('account', '/account'), pending)).toBe(true)
    expect(destination(to('login', '/login', false), pending)).toBe(true)
    expect(
      destination(to('view', '/v/wallboard'), { ...pending, password_change_required: false }),
    ).toBe(true)
    // Framed in a host page, a view signs in with the host's token instead (ADR-0035).
    expect(destination(to('view', '/v/wallboard?embed=1', true, { embed: '1' }), null)).toBe(true)
  })

  it('changes the password, then goes on where it was heading', async () => {
    const AccountPage = (await import('../AccountPage.vue')).default
    const fetch = serve((url) =>
      url.endsWith('/api/auth/password')
        ? new Response(null, { status: 204 })
        : Response.json({ ...someone, password_change_required: false }),
    )
    const r = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/account', name: 'account', component: AccountPage },
        { path: '/v/:viewId', name: 'view', component: { template: '<p>view</p>' } },
      ],
    })
    void r.push('/account?next=/v/wallboard')
    await r.isReady()
    const wrapper = mount(AccountPage, { global: { plugins: [r] } })

    await wrapper.get('input[name=current-password]').setValue('chosen for you')
    await wrapper.get('input[name=new-password]').setValue('one of my own')
    await wrapper.get('input[name=new-password-again]').setValue('one of mine')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('differ')
    expect(fetch).not.toHaveBeenCalled()

    await wrapper.get('input[name=new-password-again]').setValue('one of my own')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const change = fetch.mock.calls.find(([url]) => String(url).endsWith('/api/auth/password'))!
    expect(JSON.parse(String(change[1]!.body))).toEqual({
      current_password: 'chosen for you',
      new_password: 'one of my own',
    })
    expect(r.currentRoute.value.fullPath).toBe('/v/wallboard')
  })

  it('the language a person chose goes with them; one never chosen leaves the browser’s', async () => {
    const { useSession } = await import('@/stores/session')
    const session = useSession()
    session.user = { ...someone, locale: null }
    await flushPromises()
    expect(currentLocale()).toBe('en')
    session.user = { ...someone, locale: 'it' }
    await flushPromises()
    expect(currentLocale()).toBe('it')
    expect(document.documentElement.lang).toBe('it')
    setLocale('en', false)
    localStorage.removeItem('floormesh.locale')
  })

  it('saves the language chosen, and speaks it at once; the browser’s gives it back', async () => {
    const AccountPage = (await import('../AccountPage.vue')).default
    let saved: string | null = null
    const fetch = serve((url, init) => {
      if (url.endsWith('/api/auth/me/locale')) {
        saved = JSON.parse(String(init!.body)).locale
        return new Response(null, { status: 204 })
      }
      return Response.json({ ...someone, locale: saved })
    })
    const r = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/account', name: 'account', component: AccountPage }],
    })
    void r.push('/account')
    await r.isReady()
    const wrapper = mount(AccountPage, { global: { plugins: [r] } })
    expect(wrapper.get('h1').text()).toBe('Your account')

    await wrapper.get('select[name=locale]').setValue('it')
    await flushPromises()
    const call = fetch.mock.calls.find(([url]) => String(url).endsWith('/api/auth/me/locale'))!
    expect(call[1]!.method).toBe('PUT')
    expect(saved).toBe('it')
    expect(wrapper.get('h1').text()).toBe('Il tuo account')
    expect(wrapper.get('[role=status]').text()).toBe('Lingua salvata.')
    expect(localStorage.getItem('floormesh.locale')).toBe('it')

    await wrapper.get('select[name=locale]').setValue('')
    await flushPromises()
    expect(saved).toBeNull()
    expect(currentLocale()).toBe('en') // jsdom's browser speaks English
    expect(localStorage.getItem('floormesh.locale')).toBeNull()
    expect(wrapper.get('h1').text()).toBe('Your account')
  })

  it('a user of an identity provider is told where their password is', async () => {
    const AccountPage = (await import('../AccountPage.vue')).default
    const { useSession } = await import('@/stores/session')
    useSession().user = { ...someone, has_password: false }
    const r = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/account', name: 'account', component: AccountPage }],
    })
    void r.push('/account')
    await r.isReady()
    const wrapper = mount(AccountPage, { global: { plugins: [r] } })

    expect(wrapper.text()).toContain("organization's identity provider")
    expect(wrapper.find('form').exists()).toBe(false)
  })
})
