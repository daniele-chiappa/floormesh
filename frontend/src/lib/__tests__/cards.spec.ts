import { describe, expect, it } from 'vitest'

import { entity } from '@floormesh/engine/fixtures'

import { buttonGroups, cardHtml, cardOf, CARD_MAX, CARD_MIN, CARD_SIZE } from '../cards'

const card = (attributes: Record<string, unknown>, values: Record<string, unknown> = {}) =>
  entity('card-1', 10, 10, '2026-10-03T08:00:00Z', {
    kind: 'card',
    attributes: attributes as never,
    values: values as never,
  })

describe('cards', () => {
  it('reads what a card shows without trusting its attributes', () => {
    expect(cardOf(card({}))).toEqual({
      title: '',
      size: [...CARD_SIZE],
      collapsed: false,
      buttons: [],
    })
    const odd = cardOf(
      card({
        title: 'Line 3',
        size: [20, 9000],
        collapsed: true,
        buttons: [
          { entity: 'agv-01', action: 'stop', label: 'Stop it' },
          { entity: 'agv-02', action: 'resume', label: '' },
          { entity: 'agv-03' },
          'stop',
        ],
      }),
    )
    expect(odd).toEqual({
      title: 'Line 3',
      size: [CARD_MIN[0], CARD_MAX[1]],
      collapsed: true,
      buttons: [
        { entity: 'agv-01', action: 'stop', label: 'Stop it' },
        { entity: 'agv-02', action: 'resume', label: null },
      ],
    })
  })

  it('draws its template over its title and values, sanitized', () => {
    const html = cardHtml(
      card(
        {
          title: 'Line 3',
          template: '<h3>{{title}}</h3><p>{{values.queue}} boxes</p><script>alert(1)</script>',
        },
        { queue: 12 },
      ),
    )
    expect(html).toBe('<h3>Line 3</h3><p>12 boxes</p>')
  })

  it('lists its values when it has no template', () => {
    const html = cardHtml(card({ title: 'Line 3' }, { queue: 12, state: '<b>ok</b>' }))
    expect(html).toBe(
      '<dl><dt>queue</dt><dd>12</dd><dt>state</dt><dd>&lt;b&gt;ok&lt;/b&gt;</dd></dl>',
    )
  })

  it('groups its buttons by the entity they act on, in their order', () => {
    const groups = buttonGroups(
      cardOf(
        card({
          buttons: [
            { entity: 'agv-01', action: 'stop' },
            { entity: 'labeller-3', action: 'restart' },
            { entity: 'agv-01', action: 'resume' },
          ],
        }),
      ),
    )
    expect(groups.map((g) => [g.entity, g.buttons.map((b) => b.action)])).toEqual([
      ['agv-01', ['stop', 'resume']],
      ['labeller-3', ['restart']],
    ])
  })
})
