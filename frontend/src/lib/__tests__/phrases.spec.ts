import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'
import { PHRASE_ENGLISH, phrasesText, phraseText } from '@/lib/phrases'
import en from '@/locales/en'
import itMessages from '@/locales/it'

/** The values a text names: `{name}`, never a literal like `{'{'}`. */
const named = (text: string) => new Set([...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]))
/** The values the server's English names: `{name}`, `{name!r}`, `{area:.1f}`, not `{{`. */
const english = (template: string) =>
  new Set(
    [
      ...template
        .split('{{')
        .join('')
        .matchAll(/\{(\w+)(?:![rsa])?(?::[^}]*)?\}/g),
    ].map((m) => m[1]),
  )

function text(tree: object, key: string): unknown {
  return key.split('.').reduce<unknown>((at, part) => (at as Record<string, unknown>)?.[part], tree)
}

afterEach(() => setLocale('en', false))

describe("the checks' and builds' phrases", () => {
  const keys = Object.keys(PHRASE_ENGLISH)

  it('are all written in English and in Italian, naming the values the server gives', () => {
    expect(keys.length).toBeGreaterThan(0)
    const wrong = keys.filter((key) =>
      [en, itMessages].some((messages) => {
        const found = text(messages.phrases, key)
        if (typeof found !== 'string') return true
        const want = english(PHRASE_ENGLISH[key]!)
        const got = named(found)
        return got.size !== want.size || [...want].some((name) => !got.has(name))
      }),
    )
    expect(wrong).toEqual([])
  })

  it('are only those the server gives', () => {
    const leaves = (tree: object, prefix = ''): string[] =>
      Object.entries(tree).flatMap(([k, v]) =>
        typeof v === 'string' ? [`${prefix}${k}`] : leaves(v as object, `${prefix}${k}.`),
      )
    const extra = leaves(en.phrases).filter(
      (key) => key !== 'onLayer' && !key.startsWith('kinds.') && !(key in PHRASE_ENGLISH),
    )
    expect(extra).toEqual([])
  })

  it('write the sentences inside a phrase, and the kinds it names, in the language', () => {
    const why = [
      { key: 'check.vehicleNotIn.door', params: { vehicle: 'Tugger', width: 1, door: 0.9 } },
      { key: 'check.vehicleNotIn.anyway', params: { vehicle: 'truck' } },
    ]
    const lift = { key: 'check.elevatorTooSmall.goods', params: { elevator: 'lift', why } }
    const rack = { key: 'check.outsideFloor', params: { kind: 'rack', id: 'R1' } }
    const odd = { key: 'check.outsideFloor', params: { kind: 'mezzanine_deck', id: 'M1' } }
    expect(phraseText(lift, '')).toBe(
      'elevator lift is for goods, but no vehicle gets into it: Tugger needs a door 1.00 m ' +
        'wide, 0.90 m; truck does not fit',
    )
    setLocale('it', false)
    expect(phraseText(lift, '')).toBe(
      "l'ascensore lift è per le merci, ma nessun veicolo ci entra: Tugger ha bisogno di una " +
        'porta larga 1,00 m, è di 0,90 m; truck non ci entra',
    )
    expect(phraseText(rack, '')).toBe('scaffale R1 non è sul pavimento')
    expect(phraseText(odd, '')).toBe('mezzanine_deck M1 non è sul pavimento')
    const unknown = {
      ...lift,
      params: { ...lift.params, why: [{ key: 'check.later', params: {} }] },
    }
    expect(phraseText(unknown, 'the English')).toBe('the English')
  })

  it('write numbers as the language does, with the decimals of the English', () => {
    const phrase = { key: 'check.zonesOverlap', params: { a: 'a', b: 'b', area: 10 } }
    expect(phraseText(phrase, 'zones a and b overlap (10.0 m²)')).toBe(
      'zones a and b overlap (10.0 m²)',
    )
    setLocale('it', false)
    expect(phraseText(phrase, '')).toBe('le zone a e b si sovrappongono (10,0 m²)')
  })

  it("write a build's warnings, each from its phrase or as the server's English", () => {
    const english = ['zones a and b overlap (10.0 m²)', 'a third party says so']
    const phrases = [{ key: 'check.zonesOverlap', params: { a: 'a', b: 'b', area: 10 } }, null]
    setLocale('it', false)
    expect(phrasesText(english, phrases)).toEqual([
      'le zone a e b si sovrappongono (10,0 m²)',
      'a third party says so',
    ])
    expect(phrasesText(english, undefined)).toEqual(english) // a build stored before
  })

  it("choose the plural by n, and name a generator's layer", () => {
    const lines = (n: number) => ({ key: 'warning.zone.openLines', params: { n, layer: 'zone:x' } })
    expect(phraseText(lines(1), '')).toBe(
      "layer 'zone:x': one open line ignored: a zone needs a closed outline",
    )
    setLocale('it', false)
    expect(phraseText(lines(3), '')).toBe(
      'layer «zone:x»: 3 linee aperte ignorate: una zona ha bisogno di un contorno chiuso',
    )
  })

  it("give a build's warning as the server writes it, naming its layer only if it does", () => {
    const outside = { key: 'build.zone.outsideParent', params: { zone: 'porch', parent: 'hall' } }
    expect(phraseText(outside, '')).toBe("zone 'porch' reaches outside its parent 'hall'")
    const skipped = { key: 'build.layer.noRule', params: { layer: 'sketch', n: 1 } }
    expect(phraseText(skipped, '')).toBe("layer 'sketch' matches no rule: one shape skipped")
    const door = { key: 'build.elevator.doorTooWide', params: { elevator: 'lift', width: 1.9 } }
    expect(phraseText(door, '')).toBe(
      'elevator lift: a landing door 1.90 m wide does not fit its side',
    )
    setLocale('it', false)
    expect(phraseText(outside, '')).toBe('la zona «porch» esce dal suo luogo «hall»')
    expect(phraseText(door, '')).toBe(
      'ascensore lift: una porta di piano larga 1,90 m non ci sta sul suo lato',
    )
  })

  it('leave the English as it is without a phrase, or with one this page does not know', () => {
    setLocale('it', false)
    expect(phraseText(null, 'layer x: a warning of its own')).toBe('layer x: a warning of its own')
    expect(phraseText({ key: 'check.later', params: {} }, 'something new')).toBe('something new')
  })
})
