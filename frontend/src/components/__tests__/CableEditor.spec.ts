import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { CableInfo } from '@floormesh/contracts'
import type { Engine } from '@floormesh/engine'
import { setLocale } from '@/i18n'
import CableEditor from '../CableEditor.vue'

const CABLE: CableInfo = {
  spec: {
    id: 'sw-1-ap-1',
    a: { entity: 'SW-1', fixture: null, port: 'p1' },
    b: { entity: 'AP-1', fixture: null, port: null },
    kind: 'ethernet',
    status: 'installed',
    route: {
      mode: 'auto',
      prefer: 'trays',
      orthogonal: false,
      clearance: 0.1,
      waypoints: [],
      pinned: false,
    },
    widget: null,
    name: null,
    attributes: {},
    tags: [],
  },
  revision: 3,
  route: { segments: [], length: 12.5, problem: 'dangling' },
  link: null,
}

/** The little of the engine the cable editor asks for before a frame is drawn. */
function engine(): Engine {
  return {
    on: () => () => {},
    selectLink: vi.fn<(id: string | null) => void>(),
    entity: () => undefined,
    children: () => [],
    link: () => undefined,
    links: { links: new Map() },
  } as unknown as Engine
}

async function opened() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(CABLE)),
  )
  const wrapper = mount(CableEditor, { props: { engine: engine(), view: 'network' } })
  await (wrapper.vm as unknown as { open: (id: string) => Promise<void> }).open(CABLE.spec.id)
  await flushPromises()
  return wrapper
}

describe('the cable editor', () => {
  afterEach(() => {
    setLocale('en', false)
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('shows a cable’s ends, revision and length', async () => {
    const wrapper = await opened()
    const line = wrapper.get('.panel p.muted').text().replace(/\s+/g, ' ')
    expect(line).toBe('sw-1-ap-1 · SW-1:p1 → AP-1 · rev 3 · 12.5 m · dangling')
    const statuses = wrapper.findAll('select[name=cable-status] option')
    expect(statuses.map((o) => [o.attributes('value'), o.text()])).toEqual([
      ['planned', 'planned'],
      ['installed', 'installed'],
      ['faulty', 'faulty'],
      ['retired', 'retired'],
    ])
  })

  it('speaks Italian, with lengths as Italian writes them', async () => {
    setLocale('it', false)
    const wrapper = await opened()
    expect(wrapper.get('section.panel').attributes('aria-label')).toBe('Cavi')
    expect(wrapper.get('header button').attributes('aria-label')).toBe(
      'Smetti di modificare i cavi',
    )
    const line = wrapper.get('.panel p.muted').text().replace(/\s+/g, ' ')
    expect(line).toBe('sw-1-ap-1 · SW-1:p1 → AP-1 · rev. 3 · 12,5 m · un’estremità non c’è più')
    const status = wrapper.get<HTMLSelectElement>('select[name=cable-status]')
    expect(status.element.value).toBe('installed')
    expect(status.find('option:checked').text()).toBe('installato')
    expect(wrapper.get('button[name=follow-walls]').text()).toBe('Segui i muri')
    expect(wrapper.get('button[name=freeze-route]').text()).toBe('Fissa il percorso')
    expect(wrapper.text()).toContain('Punti: 0.')

    const confirm = vi.fn<(message: string) => boolean>(() => false)
    vi.stubGlobal('confirm', confirm)
    await wrapper.get('button[name=delete-cable]').trigger('click')
    expect(confirm).toHaveBeenCalledWith('Rimuovere il cavo sw-1-ap-1?')
  })

  it('asks for a new cable’s ends in Italian', async () => {
    setLocale('it', false)
    const wrapper = mount(CableEditor, { props: { engine: engine(), view: 'network' } })
    expect(wrapper.text()).toContain('Clic su un cavo per modificarlo, o aggiungine uno nuovo.')
    await wrapper.get('button[name=new-cable]').trigger('click')
    expect(wrapper.text()).toContain('Clic sulla prima estremità.')
    const editor = wrapper.vm as unknown as {
      pick: (p: { entityId: string | null; site: { x: number; y: number } }) => boolean
    }
    editor.pick({ entityId: 'SW-1', site: { x: 0, y: 0 } })
    await wrapper.vm.$nextTick()
    expect(wrapper.text()).toContain('Da SW-1: clic sull’altra estremità.')
  })
})
