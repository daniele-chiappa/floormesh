import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import { createMemoryHistory, createRouter } from 'vue-router'

import { askedLocale, currentLocale, i18n, pickLocale, setLocale } from '@/i18n'
import { formatDate, formatNumber, formatTime } from '@/lib/format'
import en from '@/locales/en'
import itMessages from '@/locales/it'
import NotFoundPage from '@/pages/NotFoundPage.vue'

/** Every text of a messages tree, by its dotted key. */
function leaves(tree: object, prefix = ''): Map<string, string> {
  const out = new Map<string, string>()
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key
    if (typeof value === 'string') out.set(path, value)
    else for (const [k, v] of leaves(value as object, path)) out.set(k, v)
  }
  return out
}

const names = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort()

afterEach(() => setLocale('en', false))

describe('the language', () => {
  it('is the first of the browser’s FloorMesh speaks, English otherwise', () => {
    expect(pickLocale(['it-IT', 'en-US'])).toBe('it')
    expect(pickLocale(['de-DE', 'fr', 'it'])).toBe('it')
    expect(pickLocale(['EN-gb'])).toBe('en')
    expect(pickLocale(['de-DE', 'fr'])).toBe('en')
    expect(pickLocale([])).toBe('en')
  })

  it('is the one a page embedding a view asks for, in its frame only', () => {
    expect(askedLocale('?embed=1&lang=it-IT')).toBe('it')
    expect(askedLocale('?embed=1&lang=de')).toBe('en')
    expect(askedLocale('?embed=1')).toBeNull()
    expect(askedLocale('?lang=it')).toBeNull() // not framed: the person's choice
  })

  it('changes the texts and the page’s lang, and is kept in the browser', () => {
    setLocale('it')
    expect(currentLocale()).toBe('it')
    expect(document.documentElement.lang).toBe('it')
    expect(localStorage.getItem('floormesh.locale')).toBe('it')
    expect(i18n.global.t('notFound.title')).toBe('Pagina non trovata')
    setLocale('en', false)
    expect(localStorage.getItem('floormesh.locale')).toBe('it') // not kept: the choice stays
    localStorage.removeItem('floormesh.locale')
  })

  it('has every English text in Italian, none empty, with the same values to fill', () => {
    const source = leaves(en)
    const italian = leaves(itMessages)
    expect([...italian.keys()].sort()).toEqual([...source.keys()].sort())
    const empty = [...italian].filter(([, text]) => !text.trim()).map(([key]) => key)
    expect(empty).toEqual([])
    const differ = [...italian]
      .filter(([key, text]) => names(text).join() !== names(source.get(key)!).join())
      .map(([key]) => key)
    expect(differ).toEqual([])
  })

  it('is followed by a translated page as it changes', async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [{ path: '/', component: NotFoundPage }],
    })
    const page = mount(NotFoundPage, { global: { plugins: [router] } })
    expect(page.get('h1').text()).toBe('Not found')
    setLocale('it', false)
    await page.vm.$nextTick()
    expect(page.get('h1').text()).toBe('Pagina non trovata')
    expect(page.get('a').text()).toBe('Torna alle tue viste')
  })
})

describe('dates and numbers', () => {
  const at = new Date(Date.UTC(2026, 10, 23, 13, 5))
  const utc = { timeZone: 'UTC' } as const

  it('are written as the interface’s language writes them', () => {
    expect(formatNumber(25000)).toBe('25,000')
    expect(formatTime(at, { ...utc, hour: '2-digit', minute: '2-digit' })).toBe('01:05 PM')
    expect(formatDate(at, utc)).toBe('11/23/2026')
    setLocale('it', false)
    expect(formatNumber(25000)).toBe('25.000')
    expect(formatTime(at, { ...utc, hour: '2-digit', minute: '2-digit' })).toBe('13:05')
    expect(formatDate(at, utc)).toBe('23/11/2026')
  })
})

describe('keys made of ids', () => {
  it('find the drawing presets by theirs, colons and hyphens included', () => {
    const { t, te } = i18n.global
    expect(t('presets.zone:danger')).toBe('Zone: danger')
    expect(t('presets.sectional-doors')).toBe('Sectional doors')
    expect(te('presets.zone:unknown')).toBe(false)
    setLocale('it', false)
    expect(t('presets.zone:danger')).toBe('Zona: pericolo')
  })
})
