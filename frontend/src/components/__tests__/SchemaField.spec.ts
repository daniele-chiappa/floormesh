import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import { CONFIG_PROBLEMS, configProblems } from '@/lib/config-problems'

import SchemaField from '../SchemaField.vue'

const SCHEMA = {
  type: 'object',
  properties: {
    broker: { $ref: '#/$defs/Broker', default: { host: 'localhost' } },
    qos: { enum: [0, 1, 2], default: 0 },
    retain: { type: 'boolean', default: false },
    events: { type: 'array', items: { type: 'string' } },
    items: { type: 'array', items: { $ref: '#/$defs/Item' } },
    extra: { type: 'object', additionalProperties: { type: 'string' } },
    source: { $ref: '#/$defs/Source' },
  },
  $defs: {
    Broker: {
      type: 'object',
      title: 'Broker',
      properties: {
        host: { type: 'string', default: 'localhost', title: 'Host' },
        port: { type: 'integer', default: 1883, title: 'Port' },
        password: { anyOf: [{ type: 'string', format: 'password' }, { type: 'null' }] },
      },
    },
    Item: { type: 'object', properties: { topic: { type: 'string', title: 'Topic' } } },
    Source: { type: 'object', title: 'Source', properties: { path: { type: 'string' } } },
  },
}

function form(value: Record<string, unknown>, readonly = false) {
  return mount(SchemaField, {
    props: { schema: SCHEMA, root: SCHEMA, name: 'config', modelValue: value, readonly },
  })
}

function last(wrapper: ReturnType<typeof form>): unknown {
  const events = wrapper.emitted('update:modelValue')!
  return events[events.length - 1]![0]
}

describe('a form made from a JSON Schema', () => {
  it('keeps what is set only: defaults are placeholders', async () => {
    const wrapper = form({})
    const host = wrapper.get('input[name=host]')
    expect(host.attributes('placeholder')).toBe('localhost')
    await host.setValue('mosquitto')
    expect(last(wrapper)).toEqual({ broker: { host: 'mosquitto' } })

    const port = wrapper.get('input[name=port]')
    await port.setValue('8883')
    expect(last(wrapper)).toEqual({ broker: { port: 8883 } }) // a number, not text
  })

  it('asks secrets as references and says so', () => {
    const password = form({}).get('input[name=password]')
    expect(password.attributes('placeholder')).toBe('env:NAME or file:/run/secrets/name')
  })

  it('takes choices, switches and lists of values', async () => {
    const wrapper = form({})
    await wrapper.get('select[name=qos]').setValue('1')
    expect(last(wrapper)).toEqual({ qos: 1 })
    await wrapper.get('input[name=retain]').setValue(true)
    expect(last(wrapper)).toEqual({ retain: true })
    await wrapper.get('input[name=events]').setValue('zone.entered, zone.exited')
    expect(last(wrapper)).toEqual({ events: ['zone.entered', 'zone.exited'] })
  })

  it('adds and removes objects of a list', async () => {
    const wrapper = form({ items: [{ topic: 'a' }, { topic: 'b' }] })
    expect(
      wrapper.findAll<HTMLInputElement>('input[name=topic]').map((i) => i.element.value),
    ).toEqual(['a', 'b'])
    await wrapper.findAll('button.danger')[0]!.trigger('click')
    expect(last(wrapper)).toEqual({ items: [{ topic: 'b' }] })
    await wrapper.get('fieldset.objects > button').trigger('click')
    expect(last(wrapper)).toEqual({ items: [{ topic: 'a' }, { topic: 'b' }, {}] })
  })

  it('edits as written a string where the schema has an object', async () => {
    const wrapper = form({ source: '$.x' })
    const source = wrapper.get<HTMLInputElement>('input[name=source]')
    expect(source.element.value).toBe('$.x')
    expect(wrapper.text()).toContain('Source')
    await source.setValue('$.y')
    expect(last(wrapper)).toEqual({ source: '$.y' })
  })

  it('edits what it cannot draw as YAML', async () => {
    const wrapper = form({ extra: { a: '$.a' } })
    const yaml = wrapper.get<HTMLTextAreaElement>('textarea[name=extra]')
    expect(yaml.element.value).toBe('a: $.a')
    await yaml.setValue('a: $.a\nb: $.b')
    expect(last(wrapper)).toEqual({ extra: { a: '$.a', b: '$.b' } })
    await yaml.setValue('a: [unclosed')
    expect(wrapper.find('.error').exists()).toBe(true)
  })

  it('is read-only when asked', () => {
    const wrapper = form({ items: [{ topic: 'a' }] }, true)
    expect(wrapper.get('input[name=host]').attributes('readonly')).toBeDefined()
    expect(wrapper.find('fieldset.objects button').exists()).toBe(false)
  })
})

describe('a field of a connector', () => {
  const schema = {
    type: 'object',
    required: ['topic'],
    properties: {
      topic: { type: 'string' },
      client_id: { type: 'string' },
      nested: { type: 'object', properties: { port: { type: 'integer' } } },
    },
  }

  function field(problems = configProblems([])) {
    return mount(SchemaField, {
      props: { schema, root: schema, name: 'config', path: ['config'], modelValue: {} },
      global: { provide: { [CONFIG_PROBLEMS as symbol]: problems } },
    })
  }

  it('is named from the dictionary with its key beside it, and marked when required', () => {
    const wrapper = field()
    const topic = wrapper.get('[data-path="config.topic"]')
    expect(topic.text()).toContain('*')
    expect(topic.get('code').text()).toBe('topic')
    expect(topic.get('input').attributes('required')).toBeDefined()
    const client = wrapper.get('[data-path="config.client_id"]')
    expect(client.text()).not.toContain('*')
    expect(client.get('code').text()).toBe('client_id')
  })

  it("shows the check's problems beside the field, and opens their section", () => {
    const wrapper = field(
      configProblems([
        { path: ['config', 'topic'], type: 'missing', params: {}, message: 'Field required' },
        { path: ['config', 'nested', 'port'], type: 'greater_than_equal', params: { ge: 1 },
          message: 'Input should be greater than or equal to 1' }, // prettier-ignore
      ]),
    )
    const topic = wrapper.get('[data-path="config.topic"] input')
    expect(topic.attributes('aria-invalid')).toBe('true')
    const described = topic.attributes('aria-describedby')!
    expect(wrapper.get(`#${described}`).text()).toBe('Required: fill it in.')
    expect((wrapper.get('[data-path="config.nested"]').element as HTMLDetailsElement).open).toBe(
      true,
    )
    expect(wrapper.get('[data-path="config.nested.port"]').text()).toContain('At least 1.')
  })
})
