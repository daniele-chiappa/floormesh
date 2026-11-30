import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'

import HelpLink from '../HelpLink.vue'
import source from '../HelpLink.vue?raw'

afterEach(() => setLocale('en', false))

describe('a «?»', () => {
  it('opens the section of its guide in a new tab, named by what it explains', () => {
    const link = mount(HelpLink, {
      props: { guide: 'views', section: 'share-links', topic: 'Share links' },
    })
    expect(link.text()).toBe('?')
    expect(link.attributes('href')).toBe('/help/views#share-links')
    expect(link.attributes('target')).toBe('_blank')
    expect(link.attributes('rel')).toBe('noopener')
    expect(link.attributes('aria-label')).toBe('Help: Share links (opens in a new tab)')
  })

  it('opens a whole guide without a section, and speaks Italian', () => {
    setLocale('it', false)
    const link = mount(HelpLink, {
      props: { guide: 'adr/0074-the-interface-in-more-languages', topic: 'Lingue' },
    })
    expect(link.attributes('href')).toBe('/help/adr/0074-the-interface-in-more-languages')
    expect(link.attributes('aria-label')).toBe('Aiuto: Lingue (si apre in una nuova scheda)')
  })

  it('is a target of 24 px at least', () => {
    const rules = declarationsOf(source, '.help-link')
    expect(rules['min-width']).toBe('24px')
    expect(rules.height).toBe('24px')
  })
})
