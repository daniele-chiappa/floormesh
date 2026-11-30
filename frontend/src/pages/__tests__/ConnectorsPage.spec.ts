import { flushPromises, mount } from '@vue/test-utils'
import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ConnectorInstanceInfo, CurrentUser } from '@floormesh/contracts'
import { useSession } from '@/stores/session'
import { setLocale } from '@/i18n'

import ConnectorsPage from '../ConnectorsPage.vue'

const user: CurrentUser = {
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

function instance(id: string, managedBy: 'file' | 'database', revision = 1): ConnectorInstanceInfo {
  return {
    definition: {
      id,
      type: 'log',
      enabled: true,
      lost_after: null,
      manual_positions: false,
      config: { events: ['zone.entered'] },
    },
    managed_by: managedBy,
    revision,
    created_at: '2026-09-29T08:00:00Z',
    updated_at: '2026-09-29T08:00:00Z',
  }
}

const TYPES = [
  {
    type: 'log',
    direction: 'outbound',
    config_schema: {
      type: 'object',
      properties: { events: { type: 'array', items: { type: 'string' } } },
    },
  },
]

type Call = { url: string; method: string; body: unknown; headers: Record<string, string> }

function serve(handle: (call: Call) => Response | undefined) {
  const calls: Call[] = []
  vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
    const call = {
      url,
      method: init?.method ?? 'GET',
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined,
      headers: (init?.headers ?? {}) as Record<string, string>,
    }
    calls.push(call)
    const answer = handle(call)
    if (answer) return Promise.resolve(answer)
    if (url.endsWith('/api/connectors/types')) return Promise.resolve(Response.json(TYPES))
    if (url.endsWith('/api/connectors'))
      return Promise.resolve(
        Response.json([{ id: 'out', type: 'log', direction: 'outbound', state: 'connected',
          last_error: null, last_message_at: null, messages_total: 7, rejected_total: 0,
          dropped_total: 0, messages_per_second: 0.5 }]), // prettier-ignore
      )
    if (url.endsWith('/log')) return Promise.resolve(Response.json([]))
    if (url.endsWith('/deliveries'))
      return Promise.resolve(Response.json({ deliveries: [], pending: 0, failed: 0 }))
    return Promise.resolve(
      Response.json([instance('out', 'database'), instance('file-one', 'file')]),
    )
  })
  return calls
}

describe('the connectors page', () => {
  beforeEach(() => setActivePinia(createPinia()))
  afterEach(() => vi.unstubAllGlobals())

  it('is read-only without connectors:manage', async () => {
    serve(() => undefined)
    useSession().user = { ...user, is_admin: false, can_manage_connectors: false }
    const wrapper = mount(ConnectorsPage)
    await flushPromises()

    expect(wrapper.get('tr[data-connector=out]').text()).toContain('connected')
    expect(wrapper.get('tr[data-connector=out]').text()).toContain('7')
    expect(wrapper.text()).toContain('An administrator, or whoever may manage connectors')
    expect(wrapper.find('button.primary').exists()).toBe(false)
    expect(wrapper.find('tr[data-connector=out] button').exists()).toBe(false)
  })

  it('saves a change with the revision it was read at, and says when it is stale', async () => {
    let stale = false
    const calls = serve(({ url, method }) => {
      if (url.endsWith('/instances/out') && method === 'GET')
        return new Response(JSON.stringify(instance('out', 'database', 3)), {
          headers: { etag: '"3"', 'content-type': 'application/json' },
        })
      if (method === 'PUT')
        return stale
          ? Response.json({ detail: 'the connector changed' }, { status: 412 })
          : Response.json(instance('out', 'database', 4))
      return undefined
    })
    useSession().user = user
    const wrapper = mount(ConnectorsPage)
    await flushPromises()
    await wrapper.get('tr[data-connector=out] a').trigger('click')
    await flushPromises()

    await wrapper.get('input[name=events]').setValue('zone.entered, zone.exited')
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Save')!
      .trigger('click')
    await flushPromises()
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.headers['if-match']).toBe('"3"')
    expect(put.body).toMatchObject({
      id: 'out',
      config: { events: ['zone.entered', 'zone.exited'] },
    })
    expect(wrapper.text()).toContain('Saved')

    stale = true
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Save')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('changed meanwhile')
  })

  it("shows the file's instances read-only, until taken over", async () => {
    const calls = serve(({ url, method }) => {
      if (url.endsWith('/instances/file-one') && method === 'GET')
        return new Response(JSON.stringify(instance('file-one', 'file')), {
          headers: { etag: '"1"', 'content-type': 'application/json' },
        })
      if (url.endsWith('/take-over')) return Response.json(instance('file-one', 'database', 2))
      return undefined
    })
    useSession().user = user
    const wrapper = mount(ConnectorsPage)
    await flushPromises()
    await wrapper.get('tr[data-connector=file-one] a').trigger('click')
    await flushPromises()

    expect(wrapper.text()).toContain('Managed by the connectors file')
    expect(wrapper.get('input[name=events]').attributes('readonly')).toBeDefined()
    expect(wrapper.findAll('button').some((b) => b.text() === 'Save')).toBe(false)
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Take over')!
      .trigger('click')
    await flushPromises()
    expect(calls.some((c) => c.url.endsWith('/file-one/take-over') && c.method === 'POST')).toBe(
      true,
    )
  })

  it('makes a connector from YAML, and tries its connection first', async () => {
    const calls = serve(({ url, method }) => {
      if (url.endsWith('/instances/test'))
        return Response.json({ ok: false, message: 'MqttError: [Errno 111] Connection refused' })
      if (url.endsWith('/instances') && method === 'POST')
        return Response.json(instance('new-one', 'database'), { status: 201 })
      return undefined
    })
    useSession().user = user
    const wrapper = mount(ConnectorsPage)
    await flushPromises()
    await wrapper.get('button.primary').trigger('click')
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'YAML')!
      .trigger('click')
    await wrapper
      .get('textarea[name=connector-yaml]')
      .setValue('id: new-one\ntype: log\nenabled: true\nconfig: {events: [zone.entered]}\n')
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Test connection')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-probe]').text()).toBe(
      'No connection: MqttError: [Errno 111] Connection refused',
    )
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Create')!
      .trigger('click')
    await flushPromises()
    const post = calls.find((c) => c.url.endsWith('/instances') && c.method === 'POST')!
    expect(post.body).toEqual({ id: 'new-one', type: 'log', enabled: true,
                                config: { events: ['zone.entered'] } }) // prettier-ignore
  })

  it('offers to try the mapping of the type the YAML names', async () => {
    const simulator = { type: 'simulator', direction: 'inbound',
                        config_schema: { type: 'object', properties: {} } } // prettier-ignore
    const mqtt = { type: 'mqtt-generic', direction: 'inbound',
                   config_schema: { type: 'object', properties: { subscriptions: {} } } } // prettier-ignore
    serve(({ url }) =>
      url.endsWith('/api/connectors/types') ? Response.json([simulator, mqtt]) : undefined,
    )
    useSession().user = user
    const wrapper = mount(ConnectorsPage)
    await flushPromises()
    await wrapper.get('button.primary').trigger('click')
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'YAML')!
      .trigger('click')
    expect(wrapper.find('input[name=sample-topic]').exists()).toBe(false) // a simulator
    await wrapper
      .get('textarea[name=connector-yaml]')
      .setValue('id: badges\ntype: mqtt-generic\nconfig: {subscriptions: []}\n')
    expect(wrapper.find('input[name=sample-topic]').exists()).toBe(true)
  })

  it('tries the mapping of an MQTT connector on a sample message', async () => {
    const mqtt = {
      type: 'mqtt-generic',
      direction: 'inbound',
      config_schema: {
        type: 'object',
        properties: { subscriptions: { type: 'array', items: { type: 'string' } } },
      },
    }
    let answer: Record<string, unknown> = {
      subscription: 0,
      captures: { badge: 'B7' },
      patches: [{ id: 'badge-B7', source: 'new', kind: 'person' }],
      removes: null,
      locations: [],
      clears: null,
      assignments: [],
      problems: [],
      notes: ['badge-B7 is there: it would be updated'],
    }
    const calls = serve(({ url }) => {
      if (url.endsWith('/api/connectors/types')) return Response.json([mqtt])
      if (url.endsWith('/try-mapping')) return Response.json(answer)
      return undefined
    })
    useSession().user = user
    const wrapper = mount(ConnectorsPage)
    await flushPromises()
    await wrapper.get('button.primary').trigger('click')
    await wrapper.get('input[name=sample-topic]').setValue('site/badge/B7')
    await wrapper.get('textarea[name=sample-payload]').setValue('{"x": 1}')
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Try')!
      .trigger('click')
    await flushPromises()

    const sent = calls.find((c) => c.url.endsWith('/try-mapping'))!
    expect(sent.body).toMatchObject({ topic: 'site/badge/B7', payload: '{"x": 1}' })
    expect(wrapper.get('[data-trial-match]').text()).toContain('Subscription 1 matches')
    expect(wrapper.get('[data-trial-match]').text()).toContain('badge = B7')
    expect(wrapper.get('[data-trial-patch]').text()).toContain('id: badge-B7')
    expect(wrapper.text()).toContain('it would be updated')

    // A subscription of storage locations (ADR-0040): the states it would write.
    answer = {
      ...answer,
      patches: [],
      locations: [{ map: 'hall', code: 'A-11', occupancy: 'full', items: [], attributes: {} }],
      notes: [],
    }
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Try')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-trial-patch]').exists()).toBe(false)
    expect(wrapper.get('[data-trial-location]').text()).toContain('code: A-11')
    answer = { ...answer, locations: [], clears: { map: 'hall', code: 'A-11' } }
    await wrapper
      .findAll('button')
      .find((b) => b.text() === 'Try')!
      .trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-trial-clears]').text()).toContain('A-11 in hall')
  })

  it("lists an outbound instance's deliveries through its outbox", async () => {
    serve(({ url, method }) => {
      if (url.endsWith('/instances/out') && method === 'GET')
        return new Response(JSON.stringify(instance('out', 'database', 3)), {
          headers: { etag: '"3"', 'content-type': 'application/json' },
        })
      if (url.endsWith('/deliveries'))
        return Response.json({
          deliveries: [
            { id: 'd-2', event: 'alarm.raised', summary: 'POST https://mes.example.com/hooks',
              state: 'pending', created_at: '2026-10-04T10:00:00Z', attempts: 3,
              next_attempt_at: '2026-10-04T10:01:00Z', delivered_at: null, failed_at: null,
              last_error: 'ConnectionError: mes.example.com answered 503' },
            { id: 'd-1', event: 'alarm.raised', summary: 'POST https://mes.example.com/hooks',
              state: 'delivered', created_at: '2026-10-04T09:00:00Z', attempts: 1,
              next_attempt_at: null, delivered_at: '2026-10-04T09:00:01Z', failed_at: null,
              last_error: null },
          ],
          pending: 1,
          failed: 0,
        }) // prettier-ignore
      return undefined
    })
    useSession().user = user
    const wrapper = mount(ConnectorsPage)
    await flushPromises()
    await wrapper.get('tr[data-connector=out] a').trigger('click')
    await flushPromises()

    const rows = wrapper.findAll('table.deliveries tr')
    expect(rows.map((r) => r.attributes('class'))).toEqual(['pending', 'delivered'])
    expect(rows[0]!.text()).toContain('pending after 3 attempts')
    expect(rows[0]!.text()).toContain('answered 503')
    expect(wrapper.text()).toContain('1 pending, 0 given up')
  })
  describe('a new connector', () => {
    const MQTT = {
      type: 'mqtt-generic',
      direction: 'inbound',
      config_schema: {
        type: 'object',
        required: ['subscriptions'],
        properties: {
          broker: {
            type: 'object',
            properties: { host: { type: 'string', default: 'localhost' } },
          },
          subscriptions: {
            type: 'array',
            minItems: 1,
            items: {
              type: 'object',
              required: ['topic'],
              properties: { topic: { type: 'string' } },
            },
          },
        },
      },
    }
    const CHECKED = {
      valid: false,
      problems: ['id: String should match pattern', 'subscriptions: Field required'],
      issues: [
        { path: ['id'], type: 'string_pattern_mismatch', params: {}, message: 'String should…' },
        {
          path: ['config', 'subscriptions'],
          type: 'missing',
          params: {},
          message: 'Field required',
        },
        { path: ['config', 'nowhere', 0], type: 'some_new_kind', params: {}, message: 'As said.' },
      ],
    }
    afterEach(() => setLocale('en', false))

    async function opened() {
      const calls = serve(({ url }) => {
        if (url.endsWith('/api/connectors/types')) return Response.json([MQTT, TYPES[0]])
        if (url.endsWith('/instances/check')) return Response.json(CHECKED)
        return undefined
      })
      useSession().user = user
      const wrapper = mount(ConnectorsPage, { attachTo: document.body })
      await flushPromises()
      await wrapper.get('button.primary').trigger('click')
      return { wrapper, calls }
    }

    it('starts from what it connects, its required fields marked and open', async () => {
      const { wrapper } = await opened()
      const choices = wrapper.findAll('input[type=radio][name=connector-type]')
      expect(choices.map((c) => (c.element as HTMLInputElement).value)).toEqual([
        'mqtt-generic',
        'log',
      ])
      expect(wrapper.get('fieldset.types legend').text()).toContain('*')
      expect(wrapper.get('[data-path="config.subscriptions"] legend').text()).toContain('*')
      expect(wrapper.get('[data-path="config.subscriptions"] legend code').text()).toBe(
        'subscriptions',
      )
      // A section right under the config opens for a new connector.
      expect((wrapper.get('[data-path="config.broker"]').element as HTMLDetailsElement).open).toBe(
        true,
      )
      // The message to try comes before the mapping.
      const html = wrapper.html()
      expect(html.indexOf('name="sample-topic"')).toBeLessThan(
        html.indexOf('data-path="config.subscriptions"'),
      )
      wrapper.unmount()
    })

    it('starts from an example of its type, and its message to try', async () => {
      const { wrapper } = await opened()
      await wrapper
        .findAll('button')
        .find((b) => b.text() === 'Start from an example')!
        .trigger('click')
      expect((wrapper.get('input[name=sample-topic]').element as HTMLInputElement).value).toBe(
        'site/north/badge/B7',
      )
      await wrapper.get('[role=tab]#connector-tab-yaml').trigger('click')
      expect(
        (wrapper.get('textarea[name=connector-yaml]').element as HTMLTextAreaElement).value,
      ).toContain('site/{zone}/badge/{badge}')
      // The log type has no example.
      await wrapper.get('[role=tab]#connector-tab-form').trigger('click')
      await wrapper.get('input[type=radio][value=log]').setValue(true)
      expect(wrapper.findAll('button').some((b) => b.text() === 'Start from an example')).toBe(
        false,
      )
      wrapper.unmount()
    })

    it('says what to fix beside each field, in words, and focuses the first', async () => {
      const { wrapper } = await opened()
      await wrapper
        .findAll('button')
        .find((b) => b.text() === 'Check')!
        .trigger('click')
      await flushPromises()

      const listed = wrapper.findAll('.problems li').map((li) => li.text())
      expect(wrapper.get('.problems h3').text()).toBe('3 things to fix')
      expect(listed[0]).toBe(
        'Id: Letters, digits and . _ : - only, starting with a letter or a digit, at most 128.',
      )
      expect(listed[1]).toBe('Subscriptions: Required: fill it in.')
      expect(listed[2]).toContain('As said.') // a kind this page does not know: its English
      const id = wrapper.get('input[name=connector-id]')
      expect(id.attributes('aria-invalid')).toBe('true')
      expect(document.activeElement).toBe(id.element)
      expect(wrapper.get('[data-path="config.subscriptions"]').text()).toContain(
        'Required: fill it in.',
      )
      setLocale('it', false)
      await flushPromises()
      await wrapper
        .findAll('button')
        .find((b) => b.text() === 'Controlla')!
        .trigger('click')
      await flushPromises()
      expect(wrapper.get('.problems h3').text()).toBe('3 cose da correggere')
      expect(wrapper.findAll('.problems li')[1]!.text()).toMatch(/: Obbligatorio: compilalo\.$/)
      wrapper.unmount()
    })

    it('edits as a form or as YAML through tabs, the arrows moving between them', async () => {
      const { wrapper } = await opened()
      const tabs = wrapper.findAll('[role=tab]')
      expect(tabs.map((tab) => tab.attributes('aria-selected'))).toEqual(['true', 'false'])
      expect(wrapper.get('[role=tabpanel]').attributes('aria-labelledby')).toBe(
        'connector-tab-form',
      )
      await tabs[0]!.trigger('keydown', { key: 'ArrowRight' })
      expect(wrapper.find('textarea[name=connector-yaml]').exists()).toBe(true)
      expect(wrapper.findAll('[role=tab]')[1]!.attributes('aria-selected')).toBe('true')
      wrapper.unmount()
    })
  })
})
