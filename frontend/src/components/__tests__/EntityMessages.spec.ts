import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { setLocale } from '@/i18n'
import EntityMessages from '../EntityMessages.vue'

const message = (ts: string, text: string, severity = 'info') => ({
  type: 'entity.message',
  ts,
  entity_id: 'agv-03',
  severity,
  code: severity === 'error' ? 'E12' : null,
  text,
  source: 'sim',
  data: {},
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('EntityMessages', () => {
  it("shows an entity's journal, the newest first, and older ones on demand", async () => {
    vi.useFakeTimers()
    const fetch = vi.fn<(url: string) => Promise<Response>>((url) =>
      Promise.resolve(
        Response.json(
          url.includes('before=')
            ? { messages: [message('2026-10-02T08:00:00Z', 'Started')], more: false }
            : {
                messages: [
                  message('2026-10-02T10:00:00Z', 'Drive overcurrent', 'error'),
                  message('2026-10-02T09:00:00Z', 'Charged'),
                ],
                more: true,
              },
        ),
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(EntityMessages, { props: { view: 'logistics', entityId: 'agv-03' } })
    await flushPromises()

    expect(fetch.mock.calls[0]![0]).toBe('/api/views/logistics/entities/agv-03/messages?limit=20')
    const items = wrapper.findAll('li')
    expect(items.map((li) => li.attributes('data-severity'))).toEqual(['error', 'info'])
    expect(items[0]!.find('.text').text()).toBe('E12 Drive overcurrent')
    await wrapper.find('button[name=older]').trigger('click')
    await flushPromises()
    expect(fetch.mock.lastCall![0]).toContain('before=2026-10-02T09%3A00%3A00Z')
    expect(wrapper.findAll('li')).toHaveLength(3)
    expect(wrapper.find('button[name=older]').exists()).toBe(false)

    vi.advanceTimersByTime(10_000) // read again while open
    expect(fetch).toHaveBeenCalledTimes(3)
  })

  it('shows, in a replay, what was said until the instant replayed', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn<(url: string) => Promise<Response>>(() =>
      Promise.resolve(
        Response.json({ messages: [message('2026-10-02T08:00:00Z', 'Started')], more: false }),
      ),
    )
    vi.stubGlobal('fetch', fetch)
    const at = Date.parse('2026-10-02T09:30:00Z')
    const wrapper = mount(EntityMessages, {
      props: { view: 'logistics', entityId: 'agv-03', until: at },
    })
    await flushPromises()
    expect(fetch.mock.calls[0]![0]).toContain('before=2026-10-02T09%3A30%3A00.000Z')
    expect(wrapper.findAll('li')).toHaveLength(1)

    // As it plays: read again at most once a second, never every ten seconds on its own.
    await wrapper.setProps({ until: at + 200 })
    await wrapper.setProps({ until: at + 400 })
    vi.advanceTimersByTime(1000)
    await flushPromises()
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(fetch.mock.lastCall![0]).toContain('before=2026-10-02T09%3A30%3A00.400Z')
    vi.advanceTimersByTime(10_000)
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('shows nothing for an entity that never had a message', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(Response.json({ messages: [], more: false })))
    const wrapper = mount(EntityMessages, { props: { view: 'logistics', entityId: 'agv-01' } })
    await flushPromises()
    expect(wrapper.find('details').exists()).toBe(false)
  })
})

describe('EntityMessages in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('names the journal, its severities and its button', async () => {
    setLocale('it', false)
    vi.stubGlobal('fetch', () =>
      Promise.resolve(
        Response.json({
          messages: [message('2026-10-02T10:00:00Z', 'Drive overcurrent', 'error')],
          more: true,
        }),
      ),
    )
    const wrapper = mount(EntityMessages, { props: { view: 'logistics', entityId: 'agv-03' } })
    await flushPromises()
    expect(wrapper.get('summary').text()).toBe('Messaggi')
    expect(wrapper.get('.severity').text()).toBe('errore')
    expect(wrapper.get('li').attributes('data-severity')).toBe('error')
    expect(wrapper.get('button[name=older]').text()).toBe('Precedenti')
  })
})
