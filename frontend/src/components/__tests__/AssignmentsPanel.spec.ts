import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Assignment } from '@floormesh/contracts'
import AssignmentsPanel from '../AssignmentsPanel.vue'

const MORNING = {
  id: 'morning',
  calendar: 'plant',
  start: '2026-10-05T04:00:00Z',
  end: '2026-10-05T12:00:00Z',
}
const CHIARA: Assignment = {
  id: 'a-1',
  person: 'p-1',
  person_name: 'Chiara Esposito',
  target: { kind: 'entity', id: 'wb-a1' },
  shift: 'morning',
  date: '2026-10-05',
  start: MORNING.start,
  end: MORNING.end,
  source: 'manual',
  external_id: null,
  revision: 2,
  updated_at: '2026-10-04T08:00:00Z',
  updated_by: 'Planner',
}

type Fetch = (url: string, init?: RequestInit) => Promise<Response>

/** A drag's data, as browsers keep it between dragstart and drop. */
function transfer() {
  const data = new Map<string, string>()
  return {
    types: [] as string[],
    dropEffect: 'none',
    effectAllowed: 'all',
    setData(type: string, value: string) {
      data.set(type, value)
      this.types.push(type)
    },
    getData: (type: string) => data.get(type) ?? '',
  }
}

function serve(): ReturnType<typeof vi.fn<Fetch>> {
  const fetch = vi.fn<Fetch>((url, init) => {
    if (url.includes('/assignments/shifts')) {
      return Promise.resolve(Response.json({ date: '2026-10-05', shifts: [MORNING] }))
    }
    if (url.includes('/assignments/people')) {
      return Promise.resolve(
        Response.json({
          people: [
            {
              id: 'p-2',
              display_name: 'Irene De Luca',
              department: 'Assembly',
              external_id: 'HR-0043',
            },
          ],
          total: 1,
        }),
      )
    }
    if (init?.method === 'POST') return Promise.resolve(Response.json(CHIARA, { status: 201 }))
    if (init?.method === 'DELETE') return Promise.resolve(new Response(null, { status: 204 }))
    return Promise.resolve(Response.json({ assignments: [CHIARA], can_edit: true }))
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

describe('the Assignments panel', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-10-05T06:00:00Z')) // in the morning shift
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('lists who is assigned to each target in the shift, and takes someone off', async () => {
    const fetch = serve()
    const panel = mount(AssignmentsPanel, { props: { view: 'production', canEdit: true } })
    await flushPromises()

    const listed = fetch.mock.calls.map(([url]) => url).find((u) => u.includes('assignments?'))!
    expect(decodeURIComponent(listed)).toContain(`from=${MORNING.start}`)
    expect(panel.get('tr[data-target="wb-a1"]').text()).toContain('Chiara Esposito')

    await panel.get('.chip .remove').trigger('click')
    await flushPromises()
    const [url, init] = fetch.mock.calls.find(([, i]) => i?.method === 'DELETE')!
    expect(url).toBe('/api/views/production/assignments/a-1')
    expect(new Headers(init!.headers).get('if-match')).toBe('"2"')
    expect(panel.emitted('done')).toEqual([['Chiara Esposito no longer assigned to wb-a1.']])
  })

  it('assigns someone dropped on a row for the shift chosen', async () => {
    const fetch = serve()
    const panel = mount(AssignmentsPanel, { props: { view: 'production', canEdit: true } })
    await flushPromises()

    const dataTransfer = transfer()
    await panel.get('li[data-person="p-2"]').trigger('dragstart', { dataTransfer })
    await panel.get('tr[data-target="wb-a1"]').trigger('drop', { dataTransfer })
    await flushPromises()

    const [, init] = fetch.mock.calls.find(([, i]) => i?.method === 'POST')!
    expect(JSON.parse(init!.body as string)).toEqual({
      person: 'p-2',
      person_external_id: null,
      shift: 'morning',
      date: '2026-10-05',
      start: null,
      end: null,
      source: 'manual',
      external_id: null,
      target: { kind: 'entity', id: 'wb-a1' },
    })
    expect(panel.emitted('done')).toEqual([
      ['Irene De Luca assigned to wb-a1 (morning shift, 2026-10-05).'],
    ])
  })

  it('only reads, for those who may not assign', async () => {
    serve()
    const panel = mount(AssignmentsPanel, { props: { view: 'production', canEdit: false } })
    await flushPromises()
    expect(panel.find('.chip .remove').exists()).toBe(false)
    expect(panel.find('li[data-person]').exists()).toBe(false)
  })
})
