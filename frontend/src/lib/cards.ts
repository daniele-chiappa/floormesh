/**
 * Cards (ADR-0038): entities of kind `card`, whose content people write in their
 * attributes and whose `values` the server works out from their sources. What a card
 * shows, read from its attributes without trusting them: the server checks them when
 * they are written, but a card drawn here must never break the map.
 */
import type { CardButton, LiveEntity } from '@floormesh/contracts'
import { renderTemplate } from './templates'

export const CARD_KIND = 'card'

/** A card's box on the map, in pixels: its `size` is kept within these. */
export const CARD_MIN: readonly [number, number] = [120, 48]
export const CARD_MAX: readonly [number, number] = [480, 480]
export const CARD_SIZE: readonly [number, number] = [220, 160]

/** Below this many pixels a metre, a card on the map shows its title only. */
export const CARD_MIN_SCALE = 4

export interface Card {
  title: string
  /** Width and largest height of its box on the map. */
  size: [number, number]
  /** Shown folded (its title only) until someone unfolds it. */
  collapsed: boolean
  buttons: CardButton[]
}

export const isCard = (entity: LiveEntity | null | undefined): boolean => entity?.kind === CARD_KIND

const clamp = (value: number, low: number, high: number): number =>
  Math.min(high, Math.max(low, value))

function sizeOf(value: unknown): [number, number] {
  const [width, height] = Array.isArray(value) ? value : []
  return [
    clamp(typeof width === 'number' ? width : CARD_SIZE[0], CARD_MIN[0], CARD_MAX[0]),
    clamp(typeof height === 'number' ? height : CARD_SIZE[1], CARD_MIN[1], CARD_MAX[1]),
  ]
}

function buttonsOf(value: unknown): CardButton[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((item: unknown) => {
    if (!item || typeof item !== 'object') return []
    const { entity, action, label } = item as Record<string, unknown>
    if (typeof entity !== 'string' || typeof action !== 'string') return []
    return [{ entity, action, label: typeof label === 'string' && label ? label : null }]
  })
}

export function cardOf(entity: LiveEntity): Card {
  const { title, size, collapsed, buttons } = entity.attributes
  return {
    title: typeof title === 'string' ? title : '',
    size: sizeOf(size),
    collapsed: collapsed === true,
    buttons: buttonsOf(buttons),
  }
}

const NAME = /^[A-Za-z_][A-Za-z0-9_]*$/

/** A card without a template of its own: its values, one per line. */
function plainTemplate(values: Record<string, unknown>): string {
  const rows = Object.keys(values)
    .filter((name) => NAME.test(name))
    .map((name) => `<dt>${name}</dt><dd>{{values.${name}}}</dd>`)
  return rows.length ? `<dl>${rows.join('')}</dl>` : ''
}

/** A template over `{title, values}`, sanitized like the popups; without one, the values. */
export function renderCard(
  template: unknown,
  title: string,
  values: Record<string, unknown>,
  language?: string,
): string {
  const source = typeof template === 'string' && template.trim() ? template : plainTemplate(values)
  return renderTemplate(source, { title, values }, language)
}

/**
 * A card's content: its template over `{title, values}`, sanitized like the popups, its
 * numbers in `language` (the page's by default).
 */
export function cardHtml(entity: LiveEntity, language?: string): string {
  const values = (entity.values ?? {}) as Record<string, unknown>
  return renderCard(entity.attributes.template, cardOf(entity).title, values, language)
}

/**
 * A field of an entity as a card's source reads it (`status`, `attributes.queue`,
 * `metrics.rate`), as the server would: nothing of people. For previews: the server
 * works out the values people see.
 */
export function entityValue(entity: LiveEntity | null | undefined, path: string): unknown {
  if (!entity || entity.kind === 'person') return null
  let value: unknown = entity
  for (const key of path.split('.')) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null
    value = (value as Record<string, unknown>)[key]
  }
  return value ?? null
}

/** A card's buttons by the entity they act on, in their order. */
export function buttonGroups(card: Card): { entity: string; buttons: CardButton[] }[] {
  const groups = new Map<string, CardButton[]>()
  for (const button of card.buttons) {
    groups.set(button.entity, [...(groups.get(button.entity) ?? []), button])
  }
  return [...groups].map(([entity, buttons]) => ({ entity, buttons }))
}
