/**
 * `<floormesh-map view="…">`: a FloorMesh view framed in the page (ADR-0035). The map
 * and its engine live in the frame, isolated from the page; this element signs the page in
 * with the person's token when the frame asks, once for every component of the page, and
 * tells the frame to use that session (ADR-0070); it turns its own attributes and methods
 * into commands, and the frame's messages into DOM events (contracts/embed-protocol.md).
 *
 * - Attributes: `view` (the view's slug), `select` and `follow` (an entity's id), `walls`
 *   (`high`, `cut` or `low`: how walls are drawn in 3D, unless the view keeps its own).
 * - Events, with the message as `detail`: `floormesh-ready`, `floormesh-pick`,
 *   `floormesh-selection`, `floormesh-alarm`, `floormesh-search-results`,
 *   `floormesh-error`, `floormesh-auth-required` and `floormesh-token-expiring`.
 */
import type { EmbedFromView, EmbedLocation, EmbedPlace, EmbedTool } from '@floormesh/contracts'
import type { MapCommand } from '@/lib/embed'

import { onConfigure, server, session, withToken } from './connection'
import { languageOf } from './texts'

const STYLE = `
:host {
  display: block;
  height: 480px;
}
:host([hidden]) {
  display: none;
}
iframe {
  display: block;
  box-sizing: border-box;
  width: 100%;
  height: 100%;
  border: 1px solid var(--floormesh-border, #d0d7de);
  border-radius: var(--floormesh-radius, 6px);
  background: var(--floormesh-background, #ffffff);
}
`

export class FloorMeshMap extends HTMLElement {
  static observedAttributes = ['view', 'select', 'follow', 'walls', 'lang']

  private readonly frame: HTMLIFrameElement
  private ready = false
  private pending: MapCommand[] = []
  private timer: ReturnType<typeof setTimeout> | undefined
  private stopConfigure: (() => void) | undefined

  constructor() {
    super()
    const root = this.attachShadow({ mode: 'open' })
    root.innerHTML = `<style>${STYLE}</style><iframe part="frame" title="FloorMesh"></iframe>`
    this.frame = root.querySelector('iframe')!
    // The view finds its host page from the referrer: give it the page's origin, whatever
    // the page's own referrer policy says.
    this.frame.referrerPolicy = 'origin'
  }

  connectedCallback(): void {
    window.addEventListener('message', this.listen)
    this.stopConfigure = onConfigure(() => this.load())
    this.load()
  }

  disconnectedCallback(): void {
    window.removeEventListener('message', this.listen)
    this.stopConfigure?.()
    clearTimeout(this.timer)
  }

  attributeChangedCallback(name: string, before: string | null, after: string | null): void {
    if (before === after || !this.isConnected) return
    if (name === 'view' || name === 'lang') this.load()
    else if (this.ready) this.postAttribute(name, after)
  }

  /** Select an entity and centre the map on it (`null`: none); `open` its popup too. */
  select(entity: string | null, open = true): void {
    this.send({ type: 'floormesh:select', v: 1, entity, open })
  }

  /** Keep the map centred on an entity as it moves (`null`: stop). */
  follow(entity: string | null): void {
    this.send({ type: 'floormesh:follow', v: 1, entity })
  }

  /**
   * Ring an entity for a while (in a colour, `#rrggbb`), frame a place, or ring storage
   * locations (by code, with their map and floor when known).
   */
  highlight(
    subject:
      | { entity: string }
      | { place: EmbedPlace }
      | { locations: (Pick<EmbedLocation, 'code'> & Partial<EmbedLocation>)[] },
    options: { durationMs?: number; color?: string } = {},
  ): void {
    this.send({
      type: 'floormesh:highlight',
      v: 1,
      entity: 'entity' in subject ? subject.entity : null,
      place: 'place' in subject ? subject.place : null,
      locations:
        'locations' in subject
          ? subject.locations.map((l) => ({
              code: l.code,
              map: l.map ?? null,
              floor: l.floor ?? null,
            }))
          : null,
      duration_ms: options.durationMs ?? 5_000,
      color: options.color ?? null,
    })
  }

  /**
   * Search the view as its Search panel does: `floormesh-search-results` tells what it
   * found. Unless `show` is `false`, the map shows it too.
   */
  search(query: string, options: { show?: boolean } = {}): void {
    this.send({ type: 'floormesh:search', v: 1, query, show: options.show ?? true })
  }

  /** Draw walls in 3D whole, cut down where the camera looks in, or low (iteration 19);
   * refused (`floormesh-error`, `locked`) when the view keeps its own. */
  setWalls(mode: 'high' | 'cut' | 'low'): void {
    this.send({ type: 'floormesh:walls', v: 1, mode })
  }

  /** Show the whole floor (and stop following). */
  fit(): void {
    this.send({ type: 'floormesh:fit', v: 1 })
  }

  /** Open a tool panel, or an entity's window with one of its templates. */
  openWindow(subject: { tool: EmbedTool } | { entity: string; template?: string }): void {
    const tool = 'tool' in subject ? subject.tool : null
    const entity = 'entity' in subject ? subject : null
    this.send({
      type: 'floormesh:open-window',
      v: 1,
      tool,
      entity: entity?.entity ?? null,
      template: entity?.template ?? 'popup',
    })
  }

  /** Open the view in the frame, once the page has had its say (`FloorMesh.configure`). */
  private load(): void {
    clearTimeout(this.timer)
    this.timer = setTimeout(() => {
      this.ready = false
      const view = this.getAttribute('view')
      const lang = encodeURIComponent(languageOf(this))
      if (view) this.frame.src = `${server()}/v/${encodeURIComponent(view)}?embed=1&lang=${lang}`
      else this.frame.removeAttribute('src')
    }, 0)
  }

  /** An attribute's command: none for a `walls` that is no mode. */
  private postAttribute(name: string, value: string | null): void {
    if (name === 'select')
      this.post({ type: 'floormesh:select', v: 1, entity: value || null, open: true })
    else if (name === 'follow') this.post({ type: 'floormesh:follow', v: 1, entity: value || null })
    else if (value === 'high' || value === 'cut' || value === 'low')
      this.post({ type: 'floormesh:walls', v: 1, mode: value })
  }

  /** A command now, or once the view is ready. */
  private send(command: MapCommand): void {
    if (this.ready) this.post(command)
    else this.pending.push(command)
  }

  private post(message: MapCommand | { type: 'floormesh:session'; v: 1 }): void {
    this.frame.contentWindow?.postMessage(message, new URL(server()).origin)
  }

  private readonly listen = (event: MessageEvent): void => {
    if (event.source !== this.frame.contentWindow || event.origin !== new URL(server()).origin) {
      return
    }
    const message = event.data as EmbedFromView | null
    if (typeof message !== 'object' || message === null || message.v !== 1) return
    switch (message.type) {
      case 'floormesh:auth-required':
      case 'floormesh:token-expiring':
        this.signIn()
        break
      case 'floormesh:ready':
        this.ready = true
        for (const name of ['select', 'follow', 'walls']) {
          const value = this.getAttribute(name)
          if (value) this.postAttribute(name, value)
        }
        for (const command of this.pending.splice(0)) this.post(command)
        break
    }
    this.dispatchEvent(new CustomEvent(message.type.replace(':', '-'), { detail: message }))
  }

  /** The page signed in with the person's token, once for all its components (the
   * connection's exchange, renewed in time), and the frame told to use that session.
   * Without a token, the frame keeps the browser's own session. */
  private signIn(): void {
    if (!withToken()) return
    session().then(
      () => this.post({ type: 'floormesh:session', v: 1 }),
      (failure: unknown) =>
        this.dispatchEvent(
          new CustomEvent('floormesh-error', {
            detail: {
              type: 'floormesh:error',
              v: 1,
              code: 'token_refused',
              message: failure instanceof Error ? failure.message : String(failure),
            },
          }),
        ),
    )
  }
}
