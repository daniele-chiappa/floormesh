import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { entity, widget } from '@floormesh/engine/fixtures'
import type { ResolvedAction } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import WidgetActions from '../WidgetActions.vue'

const START: ResolvedAction = {
  id: 'start',
  label: 'Start',
  effect: 'set',
  confirm: null,
  style: 'primary',
  fields: [
    {
      id: 'order',
      label: 'Order',
      type: 'string',
      required: true,
      options: [],
      min: null,
      max: null,
      initial: null as never,
    },
    {
      id: 'pieces',
      label: null,
      type: 'integer',
      required: false,
      options: [],
      min: 1,
      max: null,
      initial: 10 as never,
    },
  ],
}
const ASK: ResolvedAction = {
  id: 'ask',
  label: 'Ask the bench',
  effect: 'call',
  confirm: null,
  style: 'default',
  fields: [],
}
const TEST: ResolvedAction = {
  id: 'test',
  label: 'Test',
  effect: 'command',
  confirm: 'Sound it?',
  style: 'danger',
  fields: [],
}

function mountActions(
  outcome: Record<string, unknown>,
  only?: { action: string; label?: string | null }[],
) {
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
    Response.json(outcome),
  )
  vi.stubGlobal('fetch', fetch)
  const bench = entity('wb-1', 5, 5, '2026-09-28T10:00:00Z', {
    kind: 'workbench',
    widget: widget({ widget: 'workbench', actions: [START, TEST, ASK] }),
  })
  const wrapper = mount(WidgetActions, { props: { view: 'shop', entity: bench, only } })
  return { wrapper, fetch }
}

afterEach(() => vi.unstubAllGlobals())

describe('WidgetActions', () => {
  it('offers the actions, and asks their fields before running one', async () => {
    const { wrapper, fetch } = mountActions({ action: 'start', effect: 'set', outcome: 'done' })
    expect(wrapper.findAll('button').map((b) => b.text())).toEqual([
      'Start',
      'Test',
      'Ask the bench',
    ])
    expect(wrapper.find('button[name=action-start]').attributes('data-style')).toBe('primary')
    await wrapper.find('button[name=action-start]').trigger('click')
    expect((wrapper.find('input[name=action-pieces]').element as HTMLInputElement).value).toBe('10')
    await wrapper.find('input[name=action-order]').setValue('PO-7')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    const [url, init] = fetch.mock.calls[0]!
    expect(url).toBe('/api/views/shop/entities/wb-1/actions/start')
    expect(JSON.parse(String(init?.body))).toEqual({ fields: { order: 'PO-7', pieces: 10 } })
    expect(wrapper.emitted('done')).toEqual([['Start: done']])
    expect(wrapper.find('form').exists()).toBe(false)
  })

  it('asks before running an action that says so, and tells a refusal', async () => {
    const { wrapper, fetch } = mountActions({
      action: 'test',
      effect: 'command',
      outcome: 'refused',
      message: 'busy',
    })
    const confirm = vi.fn<(message?: string) => boolean>(() => false)
    vi.stubGlobal('confirm', confirm)
    await wrapper.find('button[name=action-test]').trigger('click')
    expect(confirm).toHaveBeenCalledWith('Sound it?')
    expect(fetch).not.toHaveBeenCalled()
    confirm.mockReturnValue(true)
    await wrapper.find('button[name=action-test]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('failed')).toEqual([['Test: refused by the device (busy)']])
  })

  it("shows a card's buttons only, with its labels, one not possible now disabled", async () => {
    const { wrapper, fetch } = mountActions(
      { action: 'test', effect: 'command', outcome: 'done' },
      [
        { action: 'test', label: 'Sound the bench' },
        { action: 'stop', label: null },
      ],
    )
    vi.stubGlobal('confirm', () => true)
    const buttons = wrapper.findAll('button')
    expect(buttons.map((b) => [b.text(), b.attributes('disabled') !== undefined])).toEqual([
      ['Sound the bench', false],
      ['stop', true],
    ])
    expect(buttons[1]!.attributes('title')).toBe('Not possible now')
    await buttons[0]!.trigger('click')
    await flushPromises()
    expect(fetch.mock.calls[0]![0]).toBe('/api/views/shop/entities/wb-1/actions/test')
    expect(wrapper.emitted('done')).toEqual([['Sound the bench: done']])
  })

  it("keeps an integration's answer in the window", async () => {
    const { wrapper } = mountActions({
      action: 'ask',
      effect: 'call',
      outcome: 'done',
      attributes: null,
      values: { state: 'testing', errors: ['E12'] },
      message: 'The bench is testing',
    })
    await wrapper.find('button[name=action-ask]').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('done')).toEqual([['Ask the bench: done (The bench is testing)']])
    const answer = wrapper.find('.answer')
    expect(answer.find('p').text()).toBe('The bench is testing')
    expect(answer.findAll('dd').map((d) => d.text())).toEqual(['testing', '["E12"]'])
    await answer.find('button[name=answer-close]').trigger('click')
    expect(wrapper.find('.answer').exists()).toBe(false)
  })
})

describe('WidgetActions in Italian', () => {
  afterEach(() => setLocale('en', false))

  it("says an action's outcome, a device's or a call's, in the reader's language", async () => {
    setLocale('it', false)
    vi.stubGlobal('confirm', () => true)
    const refused = mountActions({ action: 'test', effect: 'command', outcome: 'refused' })
    await refused.wrapper.get('button[name=action-test]').trigger('click')
    await flushPromises()
    expect(refused.wrapper.emitted('failed')).toEqual([['Test: rifiutato dal dispositivo']])

    const call = mountActions({ action: 'ask', effect: 'call', outcome: 'timed_out' })
    await call.wrapper.get('button[name=action-ask]').trigger('click')
    await flushPromises()
    expect(call.wrapper.emitted('failed')).toEqual([['Ask the bench: nessuna risposta']])
    expect(call.wrapper.get('button[name=answer-close]').attributes('title')).toBe('Nascondi')

    const card = mountActions({ action: 'test', effect: 'command', outcome: 'done' }, [
      { action: 'stop', label: null },
    ])
    expect(card.wrapper.get('button[name=action-stop]').attributes('title')).toBe(
      'Non possibile adesso',
    )
  })
})
