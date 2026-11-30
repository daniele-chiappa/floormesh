import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WidgetLibrary } from '@floormesh/engine'
import { entity, widget } from '@floormesh/engine/fixtures'
import type { WidgetInfo } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import EntityActions from '../EntityActions.vue'

const CART = {
  id: 'cart',
  version: '0.1.0',
  name: 'Cart',
  match: { kind: 'cart', tags_any: [], where: null },
  parts: [],
  spec: {
    id: 'cart',
    version: '0.1.0',
    name: 'Cart',
    match: { kind: 'cart', tags_any: [], where: null },
    attributes_schema: { load: 'string', weight: 'number', urgent: 'boolean' },
    parts: [],
    base: { view2d: null, view3d: null, templates: null, parts: null },
    states: [],
    events: [],
    interaction: null,
  },
  meshes: {},
  assets: {},
} as unknown as WidgetInfo

function mountActions(tags: string[] = []) {
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async (_url, init) =>
    init?.method === 'DELETE'
      ? new Response(null, { status: 204 })
      : Response.json({ entity: {}, revision: 2 }),
  )
  vi.stubGlobal('fetch', fetch)
  const cart = entity('cart-1', 20, 15, '2026-09-27T12:00:00Z', {
    kind: 'cart',
    tags,
    manual: true,
    attributes: { load: 'full', weight: 12 },
    widget: widget({ widget: 'cart' }),
  })
  const wrapper = mount(EntityActions, {
    props: { view: 'yard', entity: cart, widgets: WidgetLibrary.from([CART], {}) },
  })
  return { wrapper, fetch }
}

describe('actions on entities placed by hand', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('lock and unlock', async () => {
    const { wrapper, fetch } = mountActions()
    await wrapper.get('button:first-child').trigger('click')
    await flushPromises()

    const [url, init] = fetch.mock.calls[0]!
    expect(url).toBe('/api/views/yard/entities/cart-1')
    expect(init!.method).toBe('PATCH')
    expect(JSON.parse(String(init!.body))).toEqual({ locked: true })
    expect(wrapper.emitted('done')![0]).toEqual(['Locked: nobody can move it now.'])
    expect(mountActions(['locked']).wrapper.text()).toContain('Unlock')
  })

  it('edit the declared attributes with their types', async () => {
    const { wrapper, fetch } = mountActions()
    await wrapper.findAll('button')[1]!.trigger('click') // Edit
    await wrapper.get('input[name=attr-load]').setValue('')
    await wrapper.get('input[name=attr-weight]').setValue('14.5')
    await wrapper.get('input[name=attr-urgent]').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(JSON.parse(String(fetch.mock.calls[0]![1]!.body))).toEqual({
      attributes: { load: null, weight: 14.5, urgent: true },
    })
  })

  it('delete, after a confirmation', async () => {
    vi.stubGlobal('confirm', () => true)
    const { wrapper, fetch } = mountActions()
    await wrapper.find('button.danger').trigger('click')
    await flushPromises()

    expect(fetch.mock.calls[0]![1]!.method).toBe('DELETE')
    expect(wrapper.emitted('done')![0]).toEqual(['Deleted.'])
  })
})

describe("a card's actions", () => {
  afterEach(() => vi.unstubAllGlobals())

  const CARD = {
    ...CART,
    id: 'card',
    name: 'Card',
    match: { kind: 'card', tags_any: [], where: null },
    spec: {
      ...CART.spec,
      id: 'card',
      name: 'Card',
      match: { kind: 'card', tags_any: [], where: null },
      attributes_schema: {
        title: 'string',
        template: 'string',
        sources: 'object',
        buttons: 'array',
        size: 'array',
        collapsed: 'boolean',
      },
    },
  } as unknown as WidgetInfo

  function mountCard(writes: boolean) {
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
      Response.json({ entity: {}, revision: 2 }),
    )
    vi.stubGlobal('fetch', fetch)
    const card = entity('card-1', 20, 15, '2026-10-03T08:00:00Z', {
      kind: 'card',
      manual: true,
      attributes: { title: 'Line 3', collapsed: false },
      widget: widget({ widget: 'card' }),
    })
    return mount(EntityActions, {
      props: { view: 'yard', entity: card, widgets: WidgetLibrary.from([CARD], {}), writes },
    })
  }

  it('lets those who place it fold it, never more', async () => {
    const wrapper = mountCard(false)
    expect(wrapper.findAll('button').map((b) => b.text())).toEqual(['Lock', 'Edit'])
    await wrapper.findAll('button')[1]!.trigger('click')
    expect(wrapper.findAll('input').map((i) => i.attributes('name'))).toEqual(['attr-collapsed'])
  })

  it("lets the view's writers delete it (they write it in its editor)", async () => {
    const wrapper = mountCard(true)
    expect(wrapper.findAll('button').map((b) => b.text())).toEqual(['Lock', 'Edit', 'Delete'])
    await wrapper.findAll('button')[1]!.trigger('click')
    expect(wrapper.findAll('input').map((i) => i.attributes('name'))).toEqual(['attr-collapsed'])
  })
})

describe('actions on entities, in Italian', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    setLocale('en', false)
  })

  it('name their buttons and say what was done', async () => {
    setLocale('it', false)
    const { wrapper } = mountActions()
    expect(wrapper.findAll('button').map((b) => b.text())).toEqual([
      'Blocca',
      'Modifica',
      'Elimina',
    ])
    await wrapper.get('button:first-child').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('done')![0]).toEqual(['Bloccata: ora nessuno può spostarla.'])
  })

  it('say a deletion apart from its message, which the map shows in any language', async () => {
    setLocale('it', false)
    const confirm = vi.fn<(message?: string) => boolean>(() => true)
    vi.stubGlobal('confirm', confirm)
    const { wrapper } = mountActions()
    await wrapper.get('button.danger').trigger('click')
    await flushPromises()
    expect(confirm).toHaveBeenCalledWith('Eliminare cart-1?')
    expect(wrapper.emitted('done')![0]).toEqual(['Eliminata.'])
    expect(wrapper.emitted('deleted')).toEqual([['cart-1']])
  })

  it('say nothing was deleted when the server refuses', async () => {
    vi.stubGlobal('confirm', () => true)
    const { wrapper } = mountActions()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'nope' }, { status: 403 })),
    )
    await wrapper.get('button.danger').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('failed')).toBeTruthy()
    expect(wrapper.emitted('deleted')).toBeUndefined()
  })
})
