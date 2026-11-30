/**
 * `<floormesh-card view="…" card="…">`: a card of a view (ADR-0038), live: its content
 * over the values the server works out, and its buttons for people who may run them
 * (`entities:operate`). It subscribes to the card and to the entities its buttons act
 * on (`subscribe` with `entities`), and draws no map. A button whose action asks for
 * fields is run in FloorMesh itself.
 *
 * - Event: `floormesh-update`, `detail.card` the card as the view shows it, or `null`
 *   when the view does not show it now.
 * - Event: `floormesh-action`, `detail` `{entity, action, outcome}` once a button ran,
 *   or `{entity, action, error}` when it could not.
 */
import type {
  ActionOutcome,
  CardButton,
  LiveEntity,
  ResolvedAction,
  WidgetInfo,
  WsMessage,
} from '@floormesh/contracts'
import { cardHtml, cardOf } from '@/lib/cards'

import { get, onConfigure, post, server, watch } from './connection'
import { BASE_STYLE, ended } from './style'
import { fill, languageOf, textsOf } from './texts'

const STYLE = `
.title {
  display: block;
  margin: 2px 0 6px;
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
.buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.buttons:empty {
  display: none;
}
button {
  font: inherit;
  padding: 2px 10px;
  color: inherit;
  background: var(--floormesh-background, #ffffff);
  border: 1px solid var(--floormesh-border, #d0d7de);
  border-radius: var(--floormesh-radius, 6px);
  cursor: pointer;
}
button:disabled {
  cursor: default;
  opacity: 0.55;
}
button[data-style='primary'] {
  border-color: var(--floormesh-accent, #0969da);
  color: var(--floormesh-accent, #0969da);
}
button[data-style='danger'] {
  border-color: var(--floormesh-danger, #cf222e);
  color: var(--floormesh-danger, #cf222e);
}
.said {
  margin: 6px 0 0;
  color: var(--floormesh-muted, #656d76);
}
.said:empty {
  display: none;
}
`

/** Actions' labels by server and widget, as declared: for the buttons not offered now. */
const declared = new Map<string, Promise<Record<string, string>>>()
const known = new Map<string, Record<string, string>>()

function labelsOf(widget: string): Promise<Record<string, string>> {
  const key = `${server()} ${widget}`
  let labels = declared.get(key)
  if (!labels) {
    labels = get<WidgetInfo>(`/api/widgets/${encodeURIComponent(widget)}`)
      .then(
        (info) => Object.fromEntries((info.spec.actions ?? []).map((a) => [a.id, a.label])),
        () => ({}),
      )
      .then((found: Record<string, string>) => {
        known.set(key, found)
        return found
      })
    declared.set(key, labels)
  }
  return labels
}

interface Drawn {
  button: CardButton
  label: string
  action: ResolvedAction | null
  why: string
}

export class FloorMeshCard extends HTMLElement {
  static observedAttributes = ['view', 'card', 'lang']

  private readonly body: HTMLElement
  private card: LiveEntity | null = null
  private readonly targets = new Map<string, LiveEntity>()
  private canOperate = false
  /** The entities its buttons act on, as subscribed. */
  private watching = ''
  private busy = false
  private said = ''
  /** The buttons as drawn: they are drawn again only when they change. */
  private drawn = ''
  private timer: ReturnType<typeof setTimeout> | undefined
  private stop: (() => void) | undefined
  private stopConfigure: (() => void) | undefined

  constructor() {
    super()
    const root = this.attachShadow({ mode: 'open' })
    root.innerHTML = `<style>${BASE_STYLE}${STYLE}</style><div class="body" part="body"></div>`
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
    if (name === 'card') this.card = null
    this.connect()
  }

  /** Subscribe again, once the page has had its say (`FloorMesh.configure`). */
  private connect(): void {
    clearTimeout(this.timer)
    this.timer = setTimeout(() => this.subscribe(), 0)
  }

  private subscribe(): void {
    this.stop?.()
    const view = this.getAttribute('view')
    const id = this.getAttribute('card')
    if (!view || !id) {
      this.note(textsOf(this).which.card)
      return
    }
    const targets = this.wanted(id)
    this.watching = targets.join(' ')
    if (!this.card) this.note(textsOf(this).connecting)
    this.stop = watch(
      { view, entities: [id, ...targets] },
      {
        message: (message) => this.receive(message, id),
        closed: ({ error, retry }) => {
          if (!retry) this.note(ended(textsOf(this), error))
        },
      },
    )
  }

  /** The entities the card's buttons act on. */
  private wanted(id: string): string[] {
    const buttons = this.card ? cardOf(this.card).buttons : []
    return [...new Set(buttons.map((b) => b.entity))].filter((e) => e !== id).sort()
  }

  private receive(message: WsMessage, id: string): void {
    let changed = false
    if (message.type === 'snapshot') {
      this.canOperate = message.view.can_operate
      this.targets.clear()
      for (const entity of message.entities) {
        if (entity.id !== id) this.targets.set(entity.id, entity)
      }
      this.card = message.entities.find((e) => e.id === id) ?? null
      changed = true
    } else if (message.type === 'delta') {
      for (const entity of message.entities) {
        if (entity.id === id) {
          this.card = entity
          changed = true
        } else this.targets.set(entity.id, entity)
      }
    } else if (message.type === 'removed') {
      for (const gone of message.ids) this.targets.delete(gone)
      if (message.ids.includes(id)) {
        this.card = null
        changed = true
      }
    } else return
    if (changed) {
      this.dispatchEvent(new CustomEvent('floormesh-update', { detail: { card: this.card } }))
      if (this.card && this.wanted(id).join(' ') !== this.watching) this.connect()
      this.drawCard()
    } else this.drawButtons()
  }

  private drawCard(): void {
    const card = this.card
    if (!card) {
      this.note(textsOf(this).notInView)
      return
    }
    const title = document.createElement('strong')
    title.className = 'title'
    title.setAttribute('part', 'title')
    title.textContent = cardOf(card).title || card.id
    const content = document.createElement('div')
    content.className = 'content'
    content.setAttribute('aria-live', 'polite')
    // The HTML comes from cardHtml: Mustache-escaped, then sanitized by DOMPurify.
    content.innerHTML = cardHtml(card, languageOf(this))
    const buttons = document.createElement('div')
    buttons.className = 'buttons'
    buttons.setAttribute('part', 'buttons')
    const said = document.createElement('p')
    said.className = 'said'
    said.setAttribute('role', 'status')
    this.body.className = 'body'
    this.body.replaceChildren(title, content, buttons, said)
    this.drawn = ''
    this.drawButtons()
  }

  private buttons(): Drawn[] {
    if (!this.card || !this.canOperate) return []
    return cardOf(this.card).buttons.map((button) => {
      const target = this.targets.get(button.entity)
      const action = target?.widget.actions.find((a) => a.id === button.action) ?? null
      const texts = textsOf(this).card
      const why = !target
        ? fill(texts.entityGone, { entity: button.entity })
        : !action
          ? texts.notPossible
          : action.fields.length
            ? texts.asksMore
            : ''
      let label = button.label || action?.label
      if (!label && target) {
        const labels = known.get(`${server()} ${target.widget.widget}`)
        if (labels) label = labels[button.action]
        else void labelsOf(target.widget.widget).then(() => this.drawButtons())
      }
      return { button, label: label || button.action, action, why }
    })
  }

  private drawButtons(): void {
    const box = this.body.querySelector('.buttons')
    const said = this.body.querySelector('.said')
    if (!box || !said) return
    const buttons = this.buttons()
    const signature = JSON.stringify([
      this.busy,
      this.said,
      buttons.map((b) => [b.label, b.why, b.action?.style]),
    ])
    if (signature === this.drawn) return // nothing to change: a click under way stays
    this.drawn = signature
    box.replaceChildren(
      ...buttons.map((drawn) => {
        const element = document.createElement('button')
        element.type = 'button'
        element.name = `action-${drawn.button.action}`
        element.dataset.entity = drawn.button.entity
        if (drawn.action) element.dataset.style = drawn.action.style
        element.textContent = drawn.label
        element.disabled = this.busy || drawn.why !== ''
        if (drawn.why) element.title = drawn.why
        const action = drawn.action
        if (action && !drawn.why) element.onclick = () => void this.run(drawn, action)
        return element
      }),
    )
    said.textContent = this.said
  }

  private async run(drawn: Drawn, action: ResolvedAction): Promise<void> {
    if (action.confirm && !window.confirm(action.confirm)) return
    const view = this.getAttribute('view') ?? ''
    const { entity } = drawn.button
    this.busy = true
    this.said = ''
    this.drawButtons()
    const path = `/api/views/${encodeURIComponent(view)}/entities/${encodeURIComponent(
      entity,
    )}/actions/${encodeURIComponent(action.id)}`
    try {
      const outcome = await post<ActionOutcome>(path, { fields: {} })
      const message = outcome.message ? ` (${outcome.message})` : ''
      this.said = `${drawn.label}: ${textsOf(this).card.outcomes[outcome.outcome]}${message}`
      this.dispatchEvent(
        new CustomEvent('floormesh-action', { detail: { entity, action: action.id, outcome } }),
      )
    } catch (failure) {
      const error = failure instanceof Error ? failure.message : String(failure)
      this.said = `${drawn.label}: ${error}`
      this.dispatchEvent(
        new CustomEvent('floormesh-action', { detail: { entity, action: action.id, error } }),
      )
    } finally {
      this.busy = false
      this.drawButtons()
    }
  }

  private note(text: string): void {
    this.drawn = ''
    this.body.className = 'body note'
    this.body.textContent = text
  }
}
