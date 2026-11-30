import { afterEach, describe, expect, it } from 'vitest'

import book from '../../../../contracts/connector-fields.json'
import { i18n, setLocale } from '@/i18n'
import en from '@/locales/en'
import itMessages from '@/locales/it'

const languages = [
  ['en', en],
  ['it', itMessages],
] as const
const types = Object.keys(book.types)
/** What would make vue-i18n read a label as a placeholder, a plural or a link. */
const syntax = /[{}|@$]/

afterEach(() => setLocale('en', false))

describe("the connectors' fields and types", () => {
  it('name every field of every type FloorMesh ships, in English and in Italian', () => {
    expect(book.fields.length).toBeGreaterThan(100)
    for (const [code, messages] of languages) {
      const labels = messages.connectorFields as Record<string, unknown>
      const wrong = book.fields.filter((name) => {
        const label = labels[name]
        return typeof label !== 'string' || !label.trim() || syntax.test(label)
      })
      expect({ [code]: wrong }).toEqual({ [code]: [] })
      const unread = book.fields.filter((name) => !i18n.global.te(`connectorFields.${name}`, code))
      expect({ [code]: unread }).toEqual({ [code]: [] })
    }
  })

  it('say what each type is and what it connects, in English and in Italian', () => {
    expect(types).toEqual(expect.arrayContaining(['mqtt-generic', 'webhook-in', 'opcua']))
    for (const [code, messages] of languages) {
      const texts = messages.connectorTypes as Record<string, Record<string, unknown>>
      const wrong = types.filter((type) =>
        ['name', 'what'].some((part) => {
          const text = texts[type]?.[part]
          return typeof text !== 'string' || !text.trim() || syntax.test(text)
        }),
      )
      expect({ [code]: wrong }).toEqual({ [code]: [] })
      const unread = types.filter(
        (type) =>
          !i18n.global.te(`connectorTypes.${type}.name`, code) ||
          !i18n.global.te(`connectorTypes.${type}.what`, code),
      )
      expect({ [code]: unread }).toEqual({ [code]: [] })
    }
  })

  it('are only those the server has', () => {
    expect(Object.keys(en.connectorFields).filter((name) => !book.fields.includes(name))).toEqual(
      [],
    )
    expect(Object.keys(en.connectorTypes).filter((type) => !types.includes(type))).toEqual([])
  })

  it('are written in the language of the interface', () => {
    const { t } = i18n.global
    expect(t('connectorFields.client_id')).toBe('Client id')
    expect(t('connectorFields.qos')).toBe('QoS')
    expect(t('connectorTypes.mqtt-generic.name')).toBe('MQTT, inbound')
    setLocale('it', false)
    expect(t('connectorFields.client_id')).toBe('Id del client')
    expect(t('connectorFields.subscriptions')).toBe('Iscrizioni')
    expect(t('connectorFields.default')).toBe('Valore predefinito')
    expect(t('connectorTypes.mqtt-generic.name')).toBe('MQTT, in entrata')
    expect(t('connectorTypes.webhook-in.what')).toBe('Un altro sistema che ti manda dati via HTTP')
  })
})
