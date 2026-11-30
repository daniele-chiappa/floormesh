import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import MapsPage from '@/pages/MapsPage.vue'
import { useSession } from '@/stores/session'
import type { CurrentUser } from '@floormesh/contracts'

const version = (number: number, status: string, floors: string[]) => ({
  number,
  status,
  floors,
  source_hash: null,
  build_warnings: [],
})
const map = (
  slug: string,
  title: string,
  at: string,
  published: number | null,
  draft: number | null,
) => ({
  id: slug,
  slug,
  title,
  visibility: slug === 'yard' ? 'private' : 'workspace',
  access: slug === 'yard' ? 'admin' : 'read',
  published: published === null ? null : version(published, 'published', ['G', '1']),
  draft: draft === null ? null : version(draft, 'draft', ['G']),
  created_at: at,
  updated_at: at,
})

const MAPS = [
  map('warehouse-b', 'Warehouse B', '2026-11-20T10:00:00Z', 3, 3),
  map('yard', 'Yard', '2026-11-23T10:00:00Z', 1, 2),
  map('annex', 'Annex', '2026-11-22T10:00:00Z', null, 1),
]

async function page(user: Partial<CurrentUser>) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(MAPS)),
  )
  useSession().user = { can_create_maps: false, ...user } as CurrentUser
  const wrapper = mount(MapsPage, { global: { stubs: { RouterLink: RouterLinkStub } } })
  await flushPromises()
  return wrapper
}

const titles = (wrapper: Awaited<ReturnType<typeof page>>) =>
  wrapper.findAll('tbody tr td:first-child a').map((a) => a.text())

beforeEach(() => setActivePinia(createPinia()))
afterEach(() => vi.unstubAllGlobals())

describe('the maps', () => {
  it('say where each stands, who sees it and what the person may do, in words', async () => {
    const wrapper = await page({})
    expect(titles(wrapper)).toEqual(['Annex', 'Warehouse B', 'Yard'])
    const rows = wrapper.findAll('tbody tr').map((r) => r.findAll('td').map((d) => d.text()))
    expect(rows[0]!.slice(1)).toEqual([
      'Draft v1, never published',
      'Everyone signed in',
      'You read it',
    ])
    expect(rows[1]![1]).toBe('Published v3 (G, 1)')
    expect(rows[2]!.slice(1)).toEqual([
      'Published v1 (G, 1) · draft v2 in progress',
      'Private',
      'You manage it',
    ])
  })

  it('are found by title or address, and sorted by the last change', async () => {
    const wrapper = await page({})
    await wrapper.get('input[name=query]').setValue('WAREHOUSE')
    expect(titles(wrapper)).toEqual(['Warehouse B'])
    await wrapper.get('input[name=query]').setValue('yar')
    expect(titles(wrapper)).toEqual(['Yard'])
    await wrapper.get('input[name=query]').setValue('nothing like it')
    expect(wrapper.get('tbody').text()).toBe('No map matches “nothing like it”.')
    await wrapper.get('input[name=query]').setValue('')
    await wrapper.get('select[name=order]').setValue('changed')
    expect(titles(wrapper)).toEqual(['Yard', 'Annex', 'Warehouse B'])
  })

  it('offer a new one to whoever may create maps', async () => {
    expect((await page({})).findAllComponents(RouterLinkStub).map((l) => l.text())).not.toContain(
      'New map',
    )
    const link = (await page({ can_create_maps: true }))
      .findAllComponents(RouterLinkStub)
      .find((l) => l.text() === 'New map')!
    expect(link.props('to')).toEqual({ name: 'map-new' })
  })
})
