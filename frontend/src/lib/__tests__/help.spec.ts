import { describe, expect, it } from 'vitest'

import { linkOf, renderGuide, slugOf } from '../help'

describe("the guides' anchors", () => {
  it('are made as GitHub makes them', () => {
    expect(slugOf('Share links')).toBe('share-links')
    expect(slugOf('`FloorMesh.configure(options)`')).toBe('floormeshconfigureoptions')
    expect(slugOf('Amendment (2026-11-27): the web components')).toBe(
      'amendment-2026-11-27-the-web-components',
    )
    expect(slugOf('People and privacy')).toBe('people-and-privacy')
    expect(slugOf('Lo «stato» e così via')).toBe('lo-stato-e-così-via')
  })

  it('are given to every heading, a repeated one numbered', () => {
    const { html, headings } = renderGuide(
      '# Views\n\n## Links\n\ntext\n\n## `<floormesh-map>`\n\n## Links\n',
      'views',
    )
    expect(headings).toEqual([
      { depth: 1, text: 'Views', id: 'views' },
      { depth: 2, text: 'Links', id: 'links' },
      { depth: 2, text: '<floormesh-map>', id: 'floormesh-map' },
      { depth: 2, text: 'Links', id: 'links-1' },
    ])
    expect(html).toContain('<h2 id="links">Links</h2>')
    expect(html).toContain('<h2 id="links-1">Links</h2>')
  })

  it('come from what a reader sees of a heading, entities and markup resolved', () => {
    const { html, headings } = renderGuide(
      '## **Maps** & `views`: what’s &copy; new\n\n## <scr<script>ipt>alert(1)</script>\n',
      'views',
    )
    expect(headings[0]).toEqual({
      depth: 2,
      text: 'Maps & views: what’s © new',
      id: 'maps--views-whats--new',
    })
    expect(html).not.toContain('<script')
  })

  it('lets code and tables, which scroll sideways, take the focus', () => {
    const { html } = renderGuide(
      '```yaml\nid: a\n```\n\n| a | b |\n| - | - |\n| 1 | 2 |\n',
      'views',
    )
    expect(html).toContain('<pre tabindex="0">')
    expect(html).toContain('<table tabindex="0">')
  })
})

describe("a guide's links", () => {
  it('stay in the help between guides and decisions', () => {
    expect(linkOf('maps.md', 'views')).toBe('/help/maps')
    expect(linkOf('embedding.md#their-language', 'i18n')).toBe('/help/embedding#their-language')
    expect(linkOf('adr/0074-the-interface.md', 'i18n')).toBe('/help/adr/0074-the-interface')
    expect(linkOf('../i18n.md#where', 'adr/0074-the-interface')).toBe('/help/i18n#where')
    expect(linkOf('0071-an-agent.md', 'adr/0074-the-interface')).toBe('/help/adr/0071-an-agent')
    expect(linkOf('#people-and-privacy', 'views')).toBe('#people-and-privacy')
  })

  it('to what the instance does not serve are left as text', () => {
    expect(linkOf('../frontend/src/i18n.ts', 'i18n')).toBeNull()
    expect(linkOf('../../deploy/ci/compose.yaml', 'adr/0053-ci')).toBeNull()
    expect(linkOf('wiki/guide/intranet.html', 'embedding')).toBeNull()
    const { html } = renderGuide('See [the code](../frontend/src/i18n.ts).', 'i18n')
    expect(html).toContain('<span class="unlinked">the code</span>')
    expect(html).not.toContain('href')
  })

  it('elsewhere open apart, and nothing is loaded from elsewhere', () => {
    const { html } = renderGuide(
      '[Vue](https://vuejs.org) ![a plan](https://example.com/plan.png)\n\n<script>alert(1)</script><img src=x onerror=alert(1)>',
      'views',
    )
    expect(html).toContain(
      '<a href="https://vuejs.org" target="_blank" rel="noopener noreferrer">Vue</a>',
    )
    expect(html).toContain('a plan')
    expect(html).not.toMatch(/<img|<script|onerror/)
  })
})
