import { afterEach, describe, expect, it } from 'vitest'

import { fill, languageOf, textsOf } from '../texts'

afterEach(() => {
  document.documentElement.lang = ''
  document.body.innerHTML = ''
})

describe("a web component's language", () => {
  it("is the nearest lang FloorMesh speaks: its own, its containers', the page's", () => {
    document.documentElement.lang = 'it'
    document.body.innerHTML =
      '<div lang="en-GB"><span id="inner"></span></div><span id="page"></span>' +
      '<span id="own" lang="de"></span>'
    expect(languageOf(document.getElementById('page')!)).toBe('it')
    expect(languageOf(document.getElementById('inner')!)).toBe('en')
    expect(languageOf(document.getElementById('own')!)).toBe('en') // not spoken: English
    expect(textsOf(document.getElementById('page')!).alarms.none).toBe('Nessun allarme.')
  })

  it('fills the values its texts name', () => {
    expect(fill('Nothing found for “{query}”.', { query: 'B7' })).toBe('Nothing found for “B7”.')
    expect(fill('{a} and {b}', { a: 1 })).toBe('1 and {b}')
  })
})
