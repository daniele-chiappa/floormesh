import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import type { CurrentUser, SystemInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'

import SystemPage from '../SystemPage.vue'
import source from '../SystemPage.vue?raw'

const admin: CurrentUser = {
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

const info: SystemInfo = {
  version: '0.1.0',
  env: 'production',
  started_at: '2026-09-29T08:00:00Z',
  uptime_seconds: 93784,
  python: '3.13.7',
  checks: [
    { name: 'runtime', ok: true, detail: null },
    { name: 'database', ok: false, detail: 'TimeoutError' },
  ],
  connectors: { connected: 3, error: 1 },
  entities: 42,
  live_sessions: 5,
  recent: [
    {
      at: '2026-09-29T09:00:00Z',
      level: 'error',
      event: 'connector crashed, restarting',
      logger: 'floormesh.connectors.base',
      request_id: null,
      details: 'connector=fleet',
    },
  ],
  capacity: {
    measured_at: '2026-09-29T08:00:02Z',
    seconds: 1.1,
    cpu_available: 0.62,
    ingest_us: 560,
    look_us: 80,
    update_us: 13,
    send_us: 5.4,
    target: 0.7,
    messages_per_second: 775,
    view_updates_per_second: 4667,
    session_updates_per_second: 80370,
  },
  load: {
    messages_per_second: 412.5,
    view_updates_per_second: 2062,
    session_updates_per_second: 20480,
    sessions: 24,
    cpu: 0.51,
    loop_lag_p95_ms: 3.2,
    loop_lag_max_ms: 40,
    coalescing: false,
    load: 0.83,
    more_messages_per_second: 61.2,
    more_sessions: 8,
    state: 'near',
  },
}

describe('the System page', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('says what runs, what fails and what went wrong', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json(info)))
    useSession().user = admin
    const wrapper = mount(SystemPage)
    await flushPromises()
    expect(wrapper.get('[data-version]').text()).toBe('0.1.0')
    expect(wrapper.text()).toContain('1 d 2 h 3 min')
    expect(wrapper.text()).toContain('3 connected')
    expect(wrapper.get('.checks li.error').text()).toContain('database')
    expect(wrapper.text()).toContain('connector crashed, restarting')
    const capacity = wrapper.get('[data-capacity]').text()
    expect(capacity).toContain('ingest about 780 messages a second') // estimates: 2 figures
    expect(capacity).toContain("an entity's look 80 µs (once for the views that draw it alike)")
    expect(capacity).toContain('its update in a view 13 µs')
    expect(capacity).toContain('It got 62% of a core while measuring: other work')
    const load = wrapper.get('[data-load]')
    expect(load.classes()).toContain('near')
    expect(load.text()).toContain(
      'Now: 83% of its capacity: 410 messages a second, 24 live windows',
    )
    expect(load.text()).toContain('Room for about 61 more messages a second, or 8 more windows.')
    expect(load.text()).toContain('It is near what it can carry.')
    wrapper.unmount()
  })

  it('says when the capacity was not measured', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json({ ...info, capacity: null })))
    useSession().user = admin
    const wrapper = mount(SystemPage)
    await flushPromises()
    expect(wrapper.get('[data-capacity]').text()).toContain('Not measured at start')
    wrapper.unmount()
  })

  it('is for administrators', async () => {
    const fetch = vi.fn<() => Promise<Response>>(() => Promise.resolve(Response.json(info)))
    vi.stubGlobal('fetch', fetch)
    useSession().user = { ...admin, is_admin: false }
    const wrapper = mount(SystemPage)
    await flushPromises()
    expect(wrapper.text()).toContain('Instance administrators see the system.')
    expect(fetch).not.toHaveBeenCalled()
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json(info)))
    useSession().user = admin
    const wrapper = mount(SystemPage)
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Sistema')
    const summary = wrapper.get('.summary').text()
    expect(summary).toContain('Versione 0.1.0 · production · Python 3.13.7')
    expect(summary).toContain('Attivo da 1 g 2 h 3 min')
    expect(summary).toContain('3 connessi')
    expect(summary).toContain('1 in errore')
    const capacity = wrapper.get('[data-capacity]').text()
    expect(capacity).toContain('può ricevere circa 780 messaggi al secondo')
    expect(capacity).toContain('un aggiornamento mandato a una finestra 5,4 µs')
    expect(capacity).toContain('Durante la misura ha avuto 62% di un core: il resto lo prende')
    expect(capacity).toContain('in 1,1 s.')
    expect(wrapper.get('[data-load]').text()).toBe(
      'Adesso: 83% della sua capacità: 410 messaggi al secondo, 24 finestre dal vivo che ' +
        'ricevono 20.000 aggiornamenti al secondo, 51% di un core. Il ciclo degli eventi è in ' +
        'ritardo di 3,2 ms al massimo, quasi sempre (95° percentile, ultimo minuto). Spazio per ' +
        'circa 61 messaggi al secondo in più, o per 8 finestre in più. È vicino a quello che ' +
        'può reggere.',
    )
    expect(wrapper.findAll('th').map((th) => th.text())).toEqual([
      'Quando',
      'Cosa',
      'Dettagli',
      'Richiesta',
    ])
    expect(wrapper.findAll('tbody td').map((td) => td.attributes('data-label'))).toEqual([
      'Quando',
      'Cosa',
      'Dettagli',
      'Richiesta',
    ])
    wrapper.unmount()
  })

  it('says one live window, and a server over its capacity', async () => {
    const over = { ...info.load, sessions: 1, state: 'over' as const }
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json({ ...info, load: over })))
    useSession().user = admin
    const wrapper = mount(SystemPage)
    await flushPromises()
    const load = wrapper.get('[data-load]').text()
    expect(load).toContain('1 live window receiving 20,000 updates a second')
    expect(load).not.toContain('Room for')
    expect(load).toContain('It has more work than time')
    wrapper.unmount()
  })

  it('fits a screen 320 px wide (WCAG 1.4.10)', () => {
    expect(declarationsOf(source, '.system')['overflow-wrap']).toBe('anywhere')
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 40rem)')
    for (const part of ['.recent', '.recent tbody', '.recent tr', '.recent td']) {
      expect({ [part]: narrow(part).display }).toEqual({ [part]: 'block' })
    }
    expect(narrow('.recent thead').position).toBe('absolute')
    // A row's level keeps its mark on the row's edge.
    expect(narrow('tr.error')['border-left']).toBe('3px solid var(--fm-error)')
  })
})
