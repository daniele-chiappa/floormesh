/**
 * `<floormesh-search view="…">`: search a view from the page, without its map (ADR-0040):
 * its storage locations' codes, the articles they hold, the entities it shows, as the
 * view's `search` offers them. What the person picks shows on the `<floormesh-map>` next
 * to it: the one named by `map` (its id), or else the page's first one of the same view.
 *
 * - Attributes: `view` (the view's slug), `map`, `placeholder`.
 * - Method: `search(query)`, to look for something at once.
 * - Events: `floormesh-search-results` (`detail.results`, each answer) and
 *   `floormesh-search-select` (`detail.hits`, what the person picked).
 */
import type { SearchHit, SearchResults } from '@floormesh/contracts'
import { locationsOf } from '@/lib/search'

import { get, onConfigure } from './connection'
import type { FloorMeshMap } from './map'
import { BASE_STYLE } from './style'
import { fill, textsOf } from './texts'

const STYLE = `
input {
  box-sizing: border-box;
  width: 100%;
  padding: 4px 8px;
  border: 1px solid var(--floormesh-border, #d0d7de);
  border-radius: var(--floormesh-radius, 6px);
  font: inherit;
}
h4 {
  margin: 10px 0 2px;
  color: var(--floormesh-muted, #656d76);
  font-size: 0.8em;
  text-transform: uppercase;
}
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
li {
  display: flex;
  flex-wrap: wrap;
  gap: 0 8px;
  align-items: baseline;
  padding: 3px 0;
  border-bottom: 1px solid var(--floormesh-border, #d0d7de);
}
button {
  padding: 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  font-weight: 600;
  cursor: pointer;
}
button:hover {
  color: var(--floormesh-accent, #0969da);
}
.all {
  margin-left: auto;
  color: var(--floormesh-accent, #0969da);
  font-weight: normal;
}
.article {
  margin: 4px 0 0;
}
.detail, .note {
  color: var(--floormesh-muted, #656d76);
  font-size: 0.9em;
}
.problem {
  color: var(--floormesh-danger, #cf222e);
}
`

/** Milliseconds of quiet typing before it looks. */
export const WAIT_MS = 300

export class FloorMeshSearch extends HTMLElement {
  static observedAttributes = ['view', 'placeholder', 'lang']

  private readonly input: HTMLInputElement
  private readonly results: HTMLElement
  private timer: ReturnType<typeof setTimeout> | undefined
  private asked = 0
  private stopConfigure: (() => void) | undefined

  constructor() {
    super()
    const root = this.attachShadow({ mode: 'open' })
    root.innerHTML =
      `<style>${BASE_STYLE}${STYLE}</style><div class="body" part="body">` +
      `<input type="search" part="input" autocomplete="off">` +
      `<div class="results" part="results" aria-live="polite"></div></div>`
    this.input = root.querySelector('input')!
    this.results = root.querySelector('.results')!
    this.input.addEventListener('input', () => this.schedule())
    this.input.addEventListener('keydown', (event) => {
      if (event.key === 'Enter') void this.look()
    })
  }

  connectedCallback(): void {
    this.label()
    this.stopConfigure = onConfigure(() => this.schedule())
  }

  disconnectedCallback(): void {
    clearTimeout(this.timer)
    this.stopConfigure?.()
  }

  attributeChangedCallback(name: string, before: string | null, after: string | null): void {
    if (before === after) return
    if (name === 'placeholder' || name === 'lang') this.label()
    if (name !== 'placeholder') this.schedule()
  }

  /** The field's name and hint, in the element's language (the page's placeholder wins). */
  private label(): void {
    const texts = textsOf(this).search
    this.input.setAttribute('aria-label', texts.label)
    this.input.placeholder = this.getAttribute('placeholder') ?? texts.placeholder
  }

  /** Look for `query` now; what the view found, or `null` when it could not look. */
  search(query: string): Promise<SearchResults | null> {
    this.input.value = query
    return this.look()
  }

  private schedule(): void {
    clearTimeout(this.timer)
    this.timer = setTimeout(() => void this.look(), WAIT_MS)
  }

  private async look(): Promise<SearchResults | null> {
    clearTimeout(this.timer)
    const mine = ++this.asked
    const query = this.input.value.trim()
    const view = this.getAttribute('view')
    if (!query) {
      this.results.replaceChildren()
      return null
    }
    if (!view) {
      this.note(textsOf(this).which.view)
      return null
    }
    try {
      const params = new URLSearchParams({ q: query })
      const results = await get<SearchResults>(
        `/api/views/${encodeURIComponent(view)}/search?${params}`,
      )
      if (mine !== this.asked) return null // a later query was asked meanwhile
      this.draw(results)
      this.dispatchEvent(new CustomEvent('floormesh-search-results', { detail: { results } }))
      return results
    } catch (failure) {
      if (mine === this.asked) {
        this.note(failure instanceof Error ? failure.message : String(failure), 'problem')
      }
      return null
    }
  }

  private draw(results: SearchResults): void {
    const texts = textsOf(this).search
    const parts: HTMLElement[] = results.problems.map((p) => paragraph(p, 'problem'))
    const of = (provider: SearchHit['provider']) =>
      results.hits.filter((hit) => hit.provider === provider)
    const locations = of('locations')
    if (locations.length) {
      parts.push(
        heading(texts.locations),
        this.list(locations, (h) => h.label),
      )
    }
    const articles = new Map<string, SearchHit[]>()
    for (const hit of of('articles'))
      articles.set(hit.label, [...(articles.get(hit.label) ?? []), hit])
    if (articles.size) parts.push(heading(texts.articles))
    for (const [article, hits] of articles) {
      const title = paragraph('', 'article')
      title.append(strong(article), text(` ${fill(texts.inPlaces, { n: hits.length })}`, 'detail'))
      if (hits.length > 1) title.append(this.button(texts.showAll, hits, 'all'))
      parts.push(
        title,
        this.list(hits, (h) => h.code ?? ''),
      )
    }
    const entities = of('entities')
    if (entities.length)
      parts.push(
        heading(texts.onTheMap),
        this.list(entities, (h) => h.label),
      )
    if (results.more.length) parts.push(paragraph(texts.more, 'note'))
    if (!results.hits.length && !results.problems.length) {
      parts.push(paragraph(fill(texts.nothing, { query: results.query }), 'note'))
    }
    this.results.replaceChildren(...parts)
  }

  private list(hits: SearchHit[], label: (hit: SearchHit) => string): HTMLUListElement {
    const list = document.createElement('ul')
    for (const hit of hits) {
      const item = document.createElement('li')
      const detail = [hit.detail, hit.floor].filter(Boolean).join(' · ')
      item.append(this.button(label(hit), [hit]), text(detail, 'detail'))
      list.append(item)
    }
    return list
  }

  private button(label: string, hits: SearchHit[], className?: string): HTMLButtonElement {
    const button = document.createElement('button')
    button.type = 'button'
    button.textContent = label
    if (className) button.className = className
    button.addEventListener('click', () => this.pick(hits))
    return button
  }

  /** The person picked hits: tell the page, and show them on the map next to it. */
  private pick(hits: SearchHit[]): void {
    this.dispatchEvent(new CustomEvent('floormesh-search-select', { detail: { hits } }))
    const map = this.map()
    const entity = hits[0]?.entity
    if (!map) return
    if (entity) map.select(entity)
    else map.highlight({ locations: locationsOf(hits) })
  }

  /** The map to show hits on: the one `map` names, else the page's first of this view. */
  private map(): FloorMeshMap | null {
    const id = this.getAttribute('map')
    const found = id
      ? document.getElementById(id)
      : [...document.querySelectorAll('floormesh-map')].find(
          (map) => map.getAttribute('view') === this.getAttribute('view'),
        )
    return found?.localName === 'floormesh-map' ? (found as FloorMeshMap) : null
  }

  private note(message: string, className = 'note'): void {
    this.results.replaceChildren(paragraph(message, className))
  }
}

function heading(label: string): HTMLHeadingElement {
  const element = document.createElement('h4')
  element.textContent = label
  return element
}

function paragraph(content: string, className: string): HTMLParagraphElement {
  const element = document.createElement('p')
  element.className = className
  element.textContent = content
  return element
}

function strong(content: string): HTMLElement {
  const element = document.createElement('strong')
  element.textContent = content
  return element
}

function text(content: string, className: string): HTMLSpanElement {
  const element = document.createElement('span')
  element.className = className
  element.textContent = content
  return element
}
