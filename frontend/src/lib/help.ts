/**
 * FloorMesh's guides as the help pages show them (`/help/<guide>#<section>`): the Markdown
 * the instance serves (`/api/help`), as HTML. Headings get GitHub's anchors, so that the
 * guides' links between them (`views.md#share-links`) and the «?» of the pages
 * (`HelpLink`) open the right section; links between guides stay in the help, a link
 * to a file the instance does not serve is left as text, and nothing is loaded from
 * elsewhere (no images).
 */

import DOMPurify from 'dompurify'
import { Marked } from 'marked'

/** A heading of a guide, and the anchor its section opens at. */
export interface GuideHeading {
  depth: number
  text: string
  id: string
}

/** The folder of the decisions, as the instance serves them (`adr/0074-…`). */
const DECISIONS = 'adr'

const ENTITIES: Readonly<Record<string, string>> = {
  '&amp;': '&',
  '&lt;': '<',
  '&gt;': '>',
  '&quot;': '"',
  '&#39;': "'",
  '&#x27;': "'",
}

/** The text of a heading's HTML, as a reader sees it. */
function plain(html: string): string {
  return html.replace(/<[^>]*>/g, '').replace(/&(?:amp|lt|gt|quot|#39|#x27);/g, (e) => ENTITIES[e]!)
}

/** A heading's anchor, as GitHub makes it: lower case, punctuation gone, spaces as `-`. */
export function slugOf(text: string): string {
  return text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}\s_-]/gu, '')
    .replace(/\s/g, '-')
}

const escapeHtml = (text: string) => text.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)

/** Where a guide's link leads in the help: `null` for a file the instance does not serve. */
export function linkOf(href: string, guide: string): string | null {
  if (/^[a-z][a-z0-9+.-]*:/i.test(href)) return href // another site, mail: as written
  if (href.startsWith('#')) return href
  const [path = '', hash] = href.split('#', 2)
  const parts = guide.includes('/') ? guide.split('/').slice(0, -1) : []
  for (const part of path.split('/')) {
    if (part === '..') {
      if (!parts.length) return null // outside the guides: the repository's code
      parts.pop()
    } else if (part !== '.' && part !== '') parts.push(part)
  }
  const file = parts.join('/')
  const served = /^[^/]+\.md$/.test(file) || new RegExp(`^${DECISIONS}/[^/]+\\.md$`).test(file)
  if (!served) return null
  return `/help/${file.slice(0, -'.md'.length)}${hash ? `#${hash}` : ''}`
}

/** A guide's Markdown as safe HTML, with its headings (`guide`: its name, `views`). */
export function renderGuide(
  markdown: string,
  guide: string,
): {
  html: string
  headings: GuideHeading[]
} {
  const headings: GuideHeading[] = []
  const seen = new Map<string, number>()
  const marked = new Marked({
    gfm: true,
    async: false,
    renderer: {
      heading(token) {
        const inner = this.parser.parseInline(token.tokens)
        const text = plain(inner)
        const base = slugOf(text)
        const times = seen.get(base) ?? 0
        seen.set(base, times + 1)
        const id = times ? `${base}-${times}` : base
        headings.push({ depth: token.depth, text, id })
        return `<h${token.depth} id="${escapeHtml(id)}">${inner}</h${token.depth}>\n`
      },
      link(token) {
        const inner = this.parser.parseInline(token.tokens)
        const target = linkOf(token.href, guide)
        if (target === null) return `<span class="unlinked">${inner}</span>`
        const elsewhere = /^[a-z][a-z0-9+.-]*:/i.test(target)
        const title = token.title ? ` title="${escapeHtml(token.title)}"` : ''
        const opens = elsewhere ? ' target="_blank" rel="noopener noreferrer"' : ''
        return `<a href="${escapeHtml(target)}"${title}${opens}>${inner}</a>`
      },
      image(token) {
        return escapeHtml(token.text) // nothing loaded from elsewhere: its text
      },
    },
  })
  // Code and tables scroll sideways on a narrow screen: reachable from the keyboard.
  const parsed = marked
    .parse(markdown, { async: false })
    .replace(/<(pre|table)>/g, '<$1 tabindex="0">')
  const html = DOMPurify.sanitize(parsed, {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['style', 'form', 'input', 'button', 'textarea', 'select', 'iframe', 'img'],
    FORBID_ATTR: ['style'],
    ADD_ATTR: ['target'],
    // The guides are the instance's own, and their headings keep GitHub's anchors: a
    // heading «Links» keeps `id="links"`, which DOMPurify would take for clobbering.
    SANITIZE_DOM: false,
  })
  return { html, headings }
}
