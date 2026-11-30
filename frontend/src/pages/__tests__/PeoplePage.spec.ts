import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import { useSession } from '@/stores/session'
import type { PeopleImport, Person } from '@floormesh/contracts'
import PeoplePage from '../PeoplePage.vue'
import source from '../PeoplePage.vue?raw'

function json(body: unknown, init: ResponseInit = {}): Response {
  return Response.json(body, init)
}

const ADA: Person = {
  id: 'p-1',
  display_name: 'Ada Lovelace',
  external_id: 'E1',
  badge: 'B-1',
  department: 'Assembly',
  active: true,
  attributes: { role: 'lead' },
  revision: 3,
  created_at: '2026-10-04T08:00:00Z',
  updated_at: '2026-10-04T08:00:00Z',
  entity: 'op-7',
}

/** A planner: `people:manage`, which administrators do not have by themselves (ADR-0041). */
const PLANNER = {
  id: 'u2',
  username: 'planner',
  display_name: 'Planner',
  email: null,
  is_admin: false,
  can_create_maps: false,
  can_create_views: false,
  can_manage_alarms: false,
  can_manage_connectors: false,
  can_manage_integrations: false,
  can_manage_people: true,
  password_change_required: false,
  has_password: true,
  locale: null,
  agent: false,
  teams: [],
}

type Fetch = (url: string, init?: RequestInit) => Promise<Response>

describe('PeoplePage', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    useSession().user = PLANNER
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('lists people, and saves one with the revision it read', async () => {
    const fetch = vi.fn<Fetch>((url, init) => {
      if (url.startsWith('/api/people?')) return Promise.resolve(json({ people: [ADA], total: 1 }))
      if (init?.method === 'PUT') return Promise.resolve(json({ ...ADA, revision: 4 }))
      return Promise.resolve(json(ADA, { headers: { etag: '"3"' } }))
    })
    vi.stubGlobal('fetch', fetch)
    const page = mount(PeoplePage)
    await flushPromises()

    expect(fetch.mock.calls[0]![0]).toBe('/api/people?active=true&limit=100')
    const cells = page.findAll('tbody td').map((td) => td.text())
    expect(cells).toEqual(['Ada Lovelace', 'B-1', 'Assembly', 'E1', 'op-7'])

    await page.find('tbody tr').trigger('click')
    await flushPromises()
    expect((page.find('textarea[name=attributes]').element as HTMLTextAreaElement).value).toBe(
      'role=lead',
    )
    await page.find('input[name=department]').setValue('Paint')
    await page.find('textarea[name=attributes]').setValue('role=lead\nshift=2\nfirst_aid=true')
    await page.find('form').trigger('submit')
    await flushPromises()

    const put = fetch.mock.calls.find(([, init]) => init?.method === 'PUT')!
    expect(put[0]).toBe('/api/people/p-1')
    expect(new Headers(put[1]!.headers).get('if-match')).toBe('"3"')
    expect(JSON.parse(put[1]!.body as string)).toEqual({
      display_name: 'Ada Lovelace',
      external_id: 'E1',
      badge: 'B-1',
      department: 'Paint',
      active: true,
      attributes: { role: 'lead', shift: 2, first_aid: true },
    })
    expect(page.find('.note').text()).toBe('Saved: revision 4.')
  })

  it('checks a CSV file before importing it, and tells its problems by line', async () => {
    const report: PeopleImport = {
      dry_run: true,
      created: 2,
      updated: 1,
      unchanged: 0,
      deactivated: 0,
      rejected: 1,
      problems: [{ line: 3, external_id: 'E2', message: "badge 'B-1' is on line 2 too" }],
      ignored_columns: ['Birth date'],
    }
    const fetch = vi.fn<Fetch>((url) =>
      Promise.resolve(
        url.startsWith('/api/people/import')
          ? json({ ...report, dry_run: url.includes('dry_run=true') })
          : json({ people: [], total: 0 }),
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const page = mount(PeoplePage)
    await flushPromises()

    await page.find('button[name=import]').trigger('click')
    const input = page.find('input[name=file]')
    const file = new File(['external_id,display_name\n'], 'people.csv', { type: 'text/csv' })
    Object.defineProperty(input.element, 'files', { value: [file] })
    await input.trigger('change')
    expect(page.find('button[name=apply]').attributes('disabled')).toBeDefined()

    await page.find('button[name=check]').trigger('click')
    await flushPromises()
    expect(fetch.mock.lastCall![0]).toBe('/api/people/import?dry_run=true&deactivate_missing=false')
    expect(page.find('.report').text()).toContain(
      'Would create 2, change 1, deactivate 0; 0 unchanged, 1 lines not applied.',
    )
    expect(page.find('.report').text()).toContain('Columns left out: Birth date')
    expect(page.find('.report table').text()).toContain("line 3E2badge 'B-1' is on line 2 too")

    await page.find('input[name=deactivate_missing]').setValue(true)
    expect(page.find('.report').exists()).toBe(false) // to be checked again
    await page.find('button[name=check]').trigger('click')
    await flushPromises()
    await page.find('button[name=apply]').trigger('click')
    await flushPromises()
    expect(fetch.mock.calls.map(([url]) => url)).toContain(
      '/api/people/import?dry_run=false&deactivate_missing=true',
    )
    expect(page.find('.report').text()).toContain('Done: create 2')
  })

  it('asks nothing of the registry without people:manage, and says who reads it', async () => {
    const fetch = vi.fn<Fetch>(() => Promise.resolve(json({ people: [ADA], total: 1 })))
    vi.stubGlobal('fetch', fetch)
    // An administrator: not a planner by being one.
    useSession().user = { ...PLANNER, is_admin: true, can_manage_people: false }
    const page = mount(PeoplePage)
    await flushPromises()

    const asked = fetch.mock.calls.map(([url]) => url)
    expect(asked.filter((url) => url.startsWith('/api/people'))).toEqual([])
    expect(page.get('.forbidden').text()).toBe(
      'The registry of people is for the teams that may read and write it: an administrator gives a team that permission.',
    )
    // Nothing on the page reaches the registry either: no search, no list, no export.
    for (const control of ['input[name=query]', 'table.list', 'a[download]', 'button[name=new]']) {
      expect({ [control]: page.find(control).exists() }).toEqual({ [control]: false })
    }
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const away: Person = {
      ...ADA,
      id: 'p-2',
      display_name: 'Bea Rossi',
      active: false,
      entity: null,
    }
    const report: PeopleImport = {
      dry_run: true,
      created: 12000,
      updated: 1,
      unchanged: 0,
      deactivated: 0,
      rejected: 1,
      problems: [{ line: 3, external_id: 'E2', message: 'badge taken' }],
      ignored_columns: ['Birth date'],
    }
    const fetch = vi.fn<Fetch>((url) =>
      Promise.resolve(
        url.startsWith('/api/people?')
          ? json({ people: [ADA, away], total: 12345 })
          : url.startsWith('/api/people/import')
            ? json(report)
            : json(ADA, { headers: { etag: '"3"' } }),
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const page = mount(PeoplePage)
    await flushPromises()

    const search = page.get('input[name=query]')
    const [ada, bea] = page.findAll('tbody tr')
    const texts = {
      title: page.get('h1').text(),
      new: page.get('button[name=new]').text(),
      placeholder: search.attributes('placeholder'),
      label: search.attributes('aria-label'),
      pager: page.get('.pager span').text(),
      named: ada!.get('td').attributes('data-label'),
      tracked: ada!.findAll('td')[4]!.attributes('title'),
      inactive: bea!.get('.tag').text(),
      untracked: bea!.findAll('td')[4]!.attributes('title'),
    }
    expect(texts).toEqual({
      title: 'Persone',
      new: 'Nuova persona',
      placeholder: 'Nome, badge, reparto, id esterno',
      label: 'Cerca le persone',
      pager: '1–2 di 12.345',
      named: 'Nome',
      tracked: 'Sulle mappe come op-7',
      inactive: 'non attiva',
      untracked: 'Ora non è sulle mappe',
    })

    // The name opens the person, from the keyboard too.
    await ada!.get('button.open').trigger('click')
    await flushPromises()
    expect(page.get('h2').text()).toBe('Ada Lovelace')
    await page.get('textarea[name=attributes]').setValue('role')
    await page.get('form').trigger('submit')
    await flushPromises()
    expect(page.get('.problems').text()).toBe('"role": scrivi gli attributi come nome=valore')
    await page.get('button[name=delete]').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      "Rimuovere Ada Lovelace dall'anagrafica? Se la disattivi, invece, resta.",
    )
    confirm.mockRestore()

    await page.get('button[name=import]').trigger('click')
    expect(page.get('h2').text()).toBe('Importa un file CSV')
    expect(page.get('.editor .hint').text()).toContain(
      "Un'intestazione con external_id e display_name, e badge, department, active o attributes.<name> se ci sono.",
    )
    const input = page.get('input[name=file]')
    const file = new File(['external_id,display_name\n'], 'people.csv', { type: 'text/csv' })
    Object.defineProperty(input.element, 'files', { value: [file] })
    await input.trigger('change')
    await page.get('button[name=check]').trigger('click')
    await flushPromises()
    expect(page.get('.report p').text()).toBe(
      'Se importi: 12.000 da creare, 1 da modificare, 0 da disattivare, 0 senza modifiche; righe non applicate: 1.',
    )
    expect(page.get('.report .hint').text()).toBe('Colonne lasciate fuori: Birth date')
    expect(page.get('.report td').text()).toBe('riga 3')
  })

  it('keeps its targets 24 px tall and fits a screen 320 px wide (WCAG 2.5.8, 1.4.10)', () => {
    for (const target of ['button', '.toolbar label', 'label.check', '.toolbar a']) {
      expect({ [target]: declarationsOf(source, target)['min-height'] }).toEqual({
        [target]: '24px',
      })
    }
    expect(declarationsOf(source, '.people')['overflow-wrap']).toBe('anywhere')
    expect(declarationsOf(source, '.people', '(max-width: 860px)')['grid-template-columns']).toBe(
      'minmax(0, 1fr)',
    )
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 480px)')
    expect(narrow(".toolbar input[type='search']")).toMatchObject({
      'box-sizing': 'border-box',
      width: '100%',
      'min-width': '0',
    })
    // A person's cells one under the other, each named by its column.
    expect(narrow('.list td').display).toBe('block')
    expect(narrow('.list td[data-label]::before').content).toMatch(/^attr\(data-label\)/)
    expect(narrow('.report tr')).toMatchObject({ display: 'flex', 'flex-wrap': 'wrap' })
  })
})
