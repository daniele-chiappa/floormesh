/**
 * `<floormesh-alarms view="…">`: the open alarms of a view, live, the most urgent
 * first. It subscribes to none of the view's entities (`subscribe` with `entities: []`):
 * it gets what the view is and its alarms.
 *
 * - Event: `floormesh-alarm-select`, `detail.alarm` the alarm the person picked.
 */
import type { AlarmOccurrence, Priority, WsMessage } from '@floormesh/contracts'

import { onConfigure, watch } from './connection'
import { BASE_STYLE, ended } from './style'
import { languageOf, textsOf } from './texts'

const STYLE = `
ul {
  margin: 0;
  padding: 0;
  list-style: none;
}
li + li {
  border-top: 1px solid var(--floormesh-border, #d0d7de);
}
button {
  display: grid;
  grid-template-columns: auto 1fr auto;
  gap: 2px 8px;
  width: 100%;
  padding: 6px 0;
  border: 0;
  background: none;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.priority {
  padding: 0 6px;
  border-radius: 9px;
  color: #ffffff;
  font-size: 0.8em;
  line-height: 18px;
  text-transform: uppercase;
}
.urgent { background: var(--floormesh-urgent, #a40e26); }
.high { background: var(--floormesh-high, #cf222e); }
.medium { background: var(--floormesh-medium, #bc4c00); }
.low { background: var(--floormesh-low, #6e7781); }
.title {
  font-weight: 600;
}
.when, .detail {
  color: var(--floormesh-muted, #656d76);
  font-size: 0.85em;
}
.detail {
  grid-column: 2 / 4;
}
.quiet {
  opacity: 0.65;
}
`

const ORDER: Record<Priority, number> = { urgent: 0, high: 1, medium: 2, low: 3 }

/** Active first, then the most urgent, then the latest. */
function urgency(a: AlarmOccurrence, b: AlarmOccurrence): number {
  return (
    Number(b.active) - Number(a.active) ||
    ORDER[a.priority] - ORDER[b.priority] ||
    b.raised_at.localeCompare(a.raised_at)
  )
}

export class FloorMeshAlarms extends HTMLElement {
  static observedAttributes = ['view', 'lang']

  private readonly body: HTMLElement
  private alarms = new Map<string, AlarmOccurrence>()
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

  attributeChangedCallback(_name: string, before: string | null, after: string | null): void {
    if (before !== after && this.isConnected) this.connect()
  }

  /** The alarms shown now, the most urgent first. */
  get list(): AlarmOccurrence[] {
    return [...this.alarms.values()].sort(urgency)
  }

  /** Subscribe again, once the page has had its say (`FloorMesh.configure`). */
  private connect(): void {
    clearTimeout(this.timer)
    this.timer = setTimeout(() => {
      this.stop?.()
      this.alarms.clear()
      const view = this.getAttribute('view')
      if (!view) {
        this.note(textsOf(this).which.view)
        return
      }
      this.note(textsOf(this).connecting)
      this.stop = watch(
        { view, entities: [] },
        {
          message: (message) => this.receive(message),
          closed: ({ error, retry }) => {
            if (!retry) this.note(ended(textsOf(this), error))
          },
        },
      )
    }, 0)
  }

  private receive(message: WsMessage): void {
    if (message.type === 'snapshot') {
      this.alarms = new Map(message.alarms.map((a) => [a.id, a]))
    } else if (message.type === 'alarms') {
      for (const alarm of message.alarms) this.alarms.set(alarm.id, alarm)
      for (const id of message.gone) this.alarms.delete(id)
    } else return
    this.draw()
  }

  private draw(): void {
    const alarms = this.list
    if (!alarms.length) {
      this.note(textsOf(this).alarms.none)
      return
    }
    const list = document.createElement('ul')
    for (const alarm of alarms) list.append(this.item(alarm))
    this.body.className = 'body'
    this.body.replaceChildren(list)
  }

  private item(alarm: AlarmOccurrence): HTMLLIElement {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = alarm.active && !alarm.acknowledged ? '' : 'quiet'
    const texts = textsOf(this).alarms
    const state = [
      alarm.active ? null : texts.returned,
      alarm.acknowledged ? texts.acknowledged : null,
      alarm.shelved_until ? texts.shelved : null,
    ].filter(Boolean)
    button.append(
      span(`priority ${alarm.priority}`, texts.priorities[alarm.priority]),
      span('title', alarm.title),
      span('when', new Date(alarm.raised_at).toLocaleTimeString(languageOf(this))),
      span('detail', [alarm.subject, alarm.message, ...state].filter(Boolean).join(' · ')),
    )
    button.addEventListener('click', () =>
      this.dispatchEvent(new CustomEvent('floormesh-alarm-select', { detail: { alarm } })),
    )
    const item = document.createElement('li')
    item.append(button)
    return item
  }

  private note(text: string): void {
    this.body.className = 'body note'
    this.body.textContent = text
  }
}

function span(className: string, text: string): HTMLSpanElement {
  const element = document.createElement('span')
  element.className = className
  element.textContent = text
  return element
}
