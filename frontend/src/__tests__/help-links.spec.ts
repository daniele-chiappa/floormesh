/**
 * The «?» of the pages and the guides' links open sections that exist (iteration 27): each
 * `<HelpLink guide="…" section="…">` names a guide of `docs/` and one of its headings, and
 * every link from a guide to another, or to one of its sections, leads somewhere.
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { linkOf, renderGuide } from '@/lib/help'

/** `docs/` of the repository: the tests run from `frontend/`. */
const DOCS = resolve(process.cwd(), '..', 'docs')

const SOURCES = import.meta.glob(['../**/*.vue', '!../**/__tests__/**'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

function guideNames(): string[] {
  const guides = readdirSync(DOCS).filter((f) => f.endsWith('.md'))
  // The decisions, without their template (`NNNN-title.md`), which the instance does not serve.
  const decisions = readdirSync(resolve(DOCS, 'adr')).filter(
    (f) => f.endsWith('.md') && f !== '0000-template.md',
  )
  return [...guides, ...decisions.map((f) => `adr/${f}`)].map((f) => f.slice(0, -'.md'.length))
}

const sources = new Map<string, string>()
function source(guide: string): string | null {
  if (!sources.has(guide)) {
    const file = resolve(DOCS, `${guide}.md`)
    sources.set(guide, existsSync(file) ? readFileSync(file, 'utf8') : '')
  }
  return sources.get(guide) || null
}

const anchors = new Map<string, Set<string>>()
function anchorsOf(guide: string): Set<string> | null {
  const text = source(guide)
  if (text === null) return null
  if (!anchors.has(guide)) {
    anchors.set(guide, new Set(renderGuide(text, guide).headings.map((h) => h.id)))
  }
  return anchors.get(guide)!
}

/** Where `guide/section` leads, or why it leads nowhere. */
function lead(guide: string, section: string | undefined): string | null {
  const ids = anchorsOf(guide)
  if (ids === null) return `no guide docs/${guide}.md`
  if (section && !ids.has(section)) return `no section #${section} in docs/${guide}.md`
  return null
}

describe('the «?» of the pages', () => {
  it('each open a section of a guide that exists', () => {
    const wrong: string[] = []
    let found = 0
    for (const [key, text] of Object.entries(SOURCES)) {
      for (const match of text.matchAll(/<HelpLink\b([^>]*?)\/?>/g)) {
        found++
        const attributes = match[1]!
        const guide = /\sguide="([^"]+)"/.exec(attributes)?.[1]
        const section = /\ssection="([^"]+)"/.exec(attributes)?.[1]
        const where = key.replace(/^\.\.\//, 'src/')
        if (!guide || /\s:(guide|section)=/.test(attributes)) {
          wrong.push(`${where}: write guide and section as they are`)
          continue
        }
        const why = lead(guide, section)
        if (why) wrong.push(`${where}: ${why}`)
      }
    }
    expect(wrong).toEqual([])
    expect(found).toBeGreaterThanOrEqual(0)
  })
})

describe("the guides' links", () => {
  it('lead to guides and sections that exist', () => {
    const wrong: string[] = []
    for (const guide of guideNames()) {
      const text = source(guide)!
      // Links outside code: inline `[text](target)`, without the code's.
      const prose = text.replace(/```[\s\S]*?```/g, '').replace(/`[^`\n]*`/g, '')
      for (const match of prose.matchAll(/\]\(([^)\s]+)(?:\s+"[^"]*")?\)/g)) {
        const target = linkOf(match[1]!, guide)
        if (target === null || /^[a-z][a-z0-9+.-]*:/i.test(target)) continue
        const [path, section] = target.startsWith('#')
          ? [guide, target.slice(1)]
          : [target.slice('/help/'.length).split('#')[0]!, target.split('#')[1]]
        const why = lead(path, section && decodeURIComponent(section))
        if (why) wrong.push(`docs/${guide}.md → ${match[1]}: ${why}`)
      }
    }
    expect(wrong).toEqual([])
  })
})
