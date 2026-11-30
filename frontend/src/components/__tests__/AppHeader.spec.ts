import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import AppHeader from '@/components/AppHeader.vue'
import { setLocale } from '@/i18n'
import { setPageTitle } from '@/lib/page-title'
import { useSession } from '@/stores/session'
import type { CurrentUser } from '@floormesh/contracts'

const editor: CurrentUser = {
  id: '1',
  username: 'editor',
  display_name: 'Edith Editor',
  email: null,
  is_admin: false,
  can_create_maps: true,
  can_create_views: true,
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

const page = { template: '<p>page</p>' }

async function header(user: CurrentUser | null, path = '/') {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      'home',
      'views',
      'maps',
      'map',
      'widgets',
      'alarms',
      'connectors',
      'integrations',
      'people',
      'users',
      'assets',
      'tokens',
      'system',
      'account',
      'help',
      'login',
    ].map((name) => ({
      path: name === 'home' ? '/' : name === 'map' ? '/maps/:slug' : `/${name}`,
      name,
      component: page,
    })),
  })
  useSession().user = user
  await router.push(path)
  const wrapper = mount(AppHeader, { global: { plugins: [router] }, attachTo: document.body })
  await flushPromises()
  return { wrapper, router }
}

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => {
  setLocale('en', false)
  document.body.innerHTML = ''
})

describe('the header', () => {
  it('has Views, and Build with only what the person may use; no Manage without it', async () => {
    const { wrapper } = await header(editor)
    const tops = wrapper.findAll('nav .entry').map((e) => e.text().replace('▾', ''))
    expect(tops).toEqual(['Views', 'Build'])
    await wrapper.get('button[data-menu=build]').trigger('click')
    const names = wrapper.findAll('#menu-build .name').map((e) => e.text())
    expect(names).toEqual(['Maps', 'Widgets', 'Alarm rules', 'Connectors'])
    expect(wrapper.get('#menu-build').text()).toContain("The site's plans, floor by floor")
  })

  it('gives an administrator Manage, and Integrations to whoever manages them', async () => {
    const { wrapper } = await header({ ...editor, is_admin: true, can_manage_integrations: true })
    await wrapper.get('button[data-menu=manage]').trigger('click')
    expect(wrapper.findAll('#menu-manage .name').map((e) => e.text())).toEqual([
      'Users and teams',
      'Assets',
      'API tokens',
      'System',
    ])
    await wrapper.get('button[data-menu=build]').trigger('click')
    expect(wrapper.get('#menu-build').text()).toContain('Integrations')
    expect(wrapper.get('#menu-manage').isVisible()).toBe(false) // one menu open at a time
  })

  it('marks the section of the page shown', async () => {
    const { wrapper } = await header(editor, '/maps/warehouse-b')
    expect(wrapper.get('button[data-menu=build]').classes()).toContain('current')
    await wrapper.get('button[data-menu=build]').trigger('click')
    expect(wrapper.get('#menu-build a[aria-current=page]').text()).toContain('Maps')
  })

  it('opens with the keyboard, goes through with the arrows, and Escape gives the focus back', async () => {
    const { wrapper } = await header(editor)
    const button = wrapper.get('button[data-menu=build]')
    await button.trigger('keydown', { key: 'ArrowDown' })
    await flushPromises()
    expect(button.attributes('aria-expanded')).toBe('true')
    expect(document.activeElement?.textContent).toContain('Maps')
    await wrapper.get('#menu-build').trigger('keydown', { key: 'ArrowUp' })
    await flushPromises()
    expect(document.activeElement?.textContent).toContain('Connectors') // round to the last
    await wrapper.get('#menu-build').trigger('keydown', { key: 'Escape' })
    await flushPromises()
    expect(button.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(button.element)
  })

  it('closes when the person goes to a page', async () => {
    const { wrapper, router } = await header(editor)
    await wrapper.get('button[data-menu=build]').trigger('click')
    await router.push('/maps')
    await flushPromises()
    expect(wrapper.get('button[data-menu=build]').attributes('aria-expanded')).toBe('false')
  })

  it('puts the account and Sign out in the person’s menu, and speaks Italian', async () => {
    const { wrapper } = await header(editor)
    await wrapper.get('button[data-menu=person]').trigger('click')
    expect(wrapper.get('#menu-person').text()).toContain('Your account')
    expect(wrapper.get('#menu-person button').text()).toBe('Sign out')
    expect(wrapper.get('a.entry[href="/help"]').text()).toBe('Help')
    setLocale('it', false)
    await flushPromises()
    expect(wrapper.findAll('nav .entry').map((e) => e.text().replace('▾', ''))).toEqual([
      'Viste',
      'Costruire',
    ])
    expect(wrapper.get('#menu-person button').text()).toBe('Esci')
    expect(wrapper.get('a.entry[href="/help"]').text()).toBe('Aiuto')
  })

  it('offers Sign in to nobody signed in', async () => {
    const { wrapper } = await header(null)
    expect(wrapper.find('nav').exists()).toBe(false)
    expect(wrapper.get('a.entry').text()).toBe('Sign in')
    expect(wrapper.find('a[href="/help"]').exists()).toBe(false) // the guides are for who signed in
  })
})

describe('the browser tab', () => {
  it('says what the page is, in the interface’s language', async () => {
    setPageTitle('maps')
    await flushPromises()
    expect(document.title).toBe('Maps · FloorMesh')
    setLocale('it', false)
    await flushPromises()
    expect(document.title).toBe('Mappe · FloorMesh')
    setPageTitle(null)
    await flushPromises()
    expect(document.title).toBe('FloorMesh')
  })
})
