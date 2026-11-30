/**
 * `<floormesh-entity view="…" entity="…" template="popup">`: one entity of a view, live,
 * as its widget's template shows it (the popup by default). It subscribes to that
 * entity only (`subscribe` with `entities`) and draws no map.
 *
 * - Event: `floormesh-update`, `detail.entity` the entity as the view shows it, or
 *   `null` when the view does not show it now.
 */
import type { LiveEntity, WsMessage } from '@floormesh/contracts'
import { renderTemplate } from '@/lib/templates'

import { get, onConfigure, server, watch } from './connection'
import type { EmbedMessages } from '@/locales/embed/en'

import { BASE_STYLE, ended } from './style'
import { languageOf, textsOf } from './texts'

const STYLE = `
h3 {
  margin: 4px 0 8px;
  font-size: 1.05em;
}
dl {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 2px 12px;
  margin: 0;
}
dt {
  color: var(--floormesh-muted, #656d76);
}
dd {
  margin: 0;
}
`

/** When an entity's widget has not the template asked for. */
/** What an entity shows without a template of its widget's, in the element's language. */
function fallback(texts: EmbedMessages): string {
  const { kind, status } = texts.entity
  return `<h3>{{id}}</h3><dl><dt>${kind}</dt><dd>{{kind}}</dd><dt>${status}</dt><dd>{{status}}</dd></dl>`
}

/** Template sources by server, widget and file, shared by the components of the page. */
const templates = new Map<string, Promise<string | null>>()

function template(widget: string, file: string): Promise<string | null> {
  const key = `${server()} ${widget} ${file}`
  let source = templates.get(key)
  if (!source) {
    const path = `/api/widgets/${encodeURIComponent(widget)}/files/${encodeURIComponent(file)}`
    source = get<string>(path, 'text').catch(() => {
      templates.delete(key)
      return null
    })
    templates.set(key, source)
  }
  return source
}

export class FloorMeshEntity extends HTMLElement {
  static observedAttributes = ['view', 'entity', 'template', 'lang']

  private readonly body: HTMLElement
  private entity: LiveEntity | null = null
  private drawing = 0
  private timer: ReturnType<typeof setTimeout> | undefined
  private stop: (() => void) | undefined
  private stopConfigure: (() => void) | undefined

  constructor() {
    super()
    const root = this.attachShadow({ mode: 'open' })
    root.innerHTML = `<style>${BASE_STYLE}${STYLE}</style><div class="body" part="body" aria-live="polite"></div>`
    this.body = root.querySelector('.body')!
  }

  connectedCallback(): void {
    this.stopConfigure = onConfigure(() => this.connect())
    this.connect()
  }

  disconnectedCallback(): void {
    clearTimeout(this.timer)
    this.stopConfigure?.()
    this.stop?.()
    this.stop = undefined
  }

  attributeChangedCallback(name: string, before: string | null, after: string | null): void {
    if (before === after || !this.isConnected) return
    if (name === 'template' || name === 'lang') void this.draw()
    else this.connect()
  }

  /** Subscribe again, once the page has had its say (`FloorMesh.configure`). */
  private connect(): void {
    clearTimeout(this.timer)
    this.timer = setTimeout(() => {
      this.stop?.()
      this.entity = null
      const view = this.getAttribute('view')
      const id = this.getAttribute('entity')
      if (!view || !id) {
        this.note(textsOf(this).which.entity)
        return
      }
      this.note(textsOf(this).connecting)
      this.stop = watch(
        { view, entities: [id] },
        {
          message: (message) => this.receive(message, id),
          closed: ({ error, retry }) => {
            if (!retry) this.note(ended(textsOf(this), error))
          },
        },
      )
    }, 0)
  }

  private receive(message: WsMessage, id: string): void {
    if (message.type === 'snapshot') {
      this.update(message.entities.find((e) => e.id === id) ?? null)
    } else if (message.type === 'delta') {
      const entity = message.entities.find((e) => e.id === id)
      if (entity) this.update(entity)
    } else if (message.type === 'removed' && message.ids.includes(id)) {
      this.update(null)
    }
  }

  private update(entity: LiveEntity | null): void {
    this.entity = entity
    this.dispatchEvent(new CustomEvent('floormesh-update', { detail: { entity } }))
    void this.draw()
  }

  private async draw(): Promise<void> {
    const entity = this.entity
    const turn = ++this.drawing
    if (!entity) {
      this.note(textsOf(this).notInView)
      return
    }
    const file = entity.widget.templates[this.getAttribute('template') || 'popup']
    const source = file ? await template(entity.widget.widget, file) : null
    if (turn !== this.drawing) return // a newer state was drawn meanwhile
    this.body.className = 'body'
    this.body.innerHTML = renderTemplate(
      source ?? fallback(textsOf(this)),
      entity,
      languageOf(this),
    )
  }

  private note(text: string): void {
    this.drawing++
    this.body.className = 'body note'
    this.body.textContent = text
  }
}
