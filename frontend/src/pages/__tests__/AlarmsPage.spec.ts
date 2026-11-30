import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import type { AlarmRuleInfo, CurrentUser } from '@floormesh/contracts'
import { useSession } from '@/stores/session'
import AlarmsPage from '../AlarmsPage.vue'
import source from '../AlarmsPage.vue?raw'

const RULE = {
  id: 'battery-low',
  title: 'Battery low',
  priority: 'high',
  scope: 'entity',
  enabled: true,
  revision: 1,
  spec: { kinds: ['agv'], places: [], message: null },
  created_at: '2026-09-29T07:00:00Z',
  updated_at: '2026-09-29T07:00:00Z',
} as unknown as AlarmRuleInfo

const MANAGER: CurrentUser = {
  id: 'u1',
  username: 'safety',
  display_name: 'Safety',
  email: null,
  is_admin: false,
  can_create_maps: false,
  can_create_views: false,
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

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => {
  vi.unstubAllGlobals()
  setLocale('en', false)
})

describe('the alarm rules', () => {
  it('say a priority by its edge, its name in the theme’s text on its surface (WCAG 1.4.3)', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json([RULE])),
    )
    const page = mount(AlarmsPage)
    await flushPromises()
    const badge = page.get('tr[data-rule="battery-low"] .priority')
    expect(badge.text()).toBe('high')
    const style = badge.attributes('style') ?? ''
    expect(style).toMatch(/border-color/)
    expect(style).not.toMatch(/background/) // white on a priority's colour was too faint
  })

  it('speak Italian', async () => {
    setLocale('it', false)
    const rule = { ...RULE, enabled: false, spec: { ...RULE.spec, places: ['A1'] } }
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.endsWith('/check')
          ? Response.json({ valid: true, problems: [] })
          : Response.json([rule]),
      ),
    )
    const confirm = vi.fn<(message?: string) => boolean>(() => false)
    vi.stubGlobal('confirm', confirm)
    useSession().user = MANAGER
    const page = mount(AlarmsPage)
    await flushPromises()

    expect(page.get('h1').text()).toBe("Regole d'allarme")
    expect(page.findAll('th').map((th) => th.text())).toEqual([
      'Regola',
      'Priorità',
      'Osserva',
      'In servizio',
      'Azioni',
    ])
    const cells = page.findAll('tr[data-rule="battery-low"] td')
    expect(cells.map((td) => td.text())).toEqual([
      'Battery low · battery-low',
      'alta',
      'entità · agv · in A1',
      'fuori servizio',
      'ModificaElimina',
    ])
    // Stacked on a narrow screen, each cell says its column; the actions say themselves.
    expect(cells.map((td) => td.attributes('data-label') ?? null)).toEqual([
      'Regola',
      'Priorità',
      'Osserva',
      'In servizio',
      null,
    ])

    await page.get('button[name=delete-rule]').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      'Eliminare la regola battery-low? I suoi allarmi aperti si chiudono.',
    )
    await page.get('button[name=new-rule]').trigger('click')
    await flushPromises()
    expect(page.get('h2').text()).toBe('Nuova regola')
    expect(page.get('textarea').attributes('aria-label')).toBe('La regola, in YAML')
    await page.get('button[name=check-rule]').trigger('click')
    await flushPromises()
    expect(page.get('[role=status]').text()).toBe('La regola è valida.')
  })

  it('keep their targets 24 px tall and stack at 320 px wide (WCAG 2.5.8, 1.4.10)', () => {
    expect(declarationsOf(source, 'button')['min-height']).toBe('24px')
    expect(declarationsOf(source, '.alarm-rules')['overflow-wrap']).toBe('anywhere')
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 40rem)')
    for (const part of ['.rules', '.rules tbody', '.rules tr', '.rules td']) {
      expect({ [part]: narrow(part).display }).toEqual({ [part]: 'block' })
    }
    expect(narrow('.rules thead').position).toBe('absolute')
    expect(narrow('.rules td[data-label]::before').content).toMatch(/^attr\(data-label\)/)
  })
})
