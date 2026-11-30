import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { Engine } from '@floormesh/engine'
import { entity, widget } from '@floormesh/engine/fixtures'
import type { LiveEntity, ResolvedAction } from '@floormesh/contracts'
import CardBody from '../CardBody.vue'
import MapCard from '../MapCard.vue'

const STOP: ResolvedAction = {
  id: 'stop',
  label: 'Stop',
  effect: 'command',
  confirm: null,
  style: 'danger',
  fields: [],
}

const CARD = entity('card-1', 10, 10, '2026-10-03T08:00:00Z', {
  kind: 'card',
  manual: true,
  attributes: {
    title: 'Fleet',
    template: '<p>{{values.battery}}%</p>',
    size: [240, 200],
    buttons: [
      { entity: 'agv-01', action: 'stop', label: 'Stop agv-01' },
      { entity: 'agv-09', action: 'stop' },
    ],
  } as never,
  values: { battery: 81 } as never,
  widget: widget({ widget: 'card' }),
})
const AGV = entity('agv-01', 12, 10, '2026-10-03T08:00:00Z', {
  widget: widget({ actions: [STOP] }),
})

function fakeEngine(entities: LiveEntity[], scale = 20) {
  const frames: (() => void)[] = []
  const engine = {
    entity: (id: string) => entities.find((e) => e.id === id),
    project: () => ({ x: 100, y: 80 }),
    pixelScale: () => scale,
    on: (_event: string, handler: () => void) => {
      frames.push(handler)
      return () => frames.splice(frames.indexOf(handler), 1)
    },
  }
  return engine as unknown as Engine
}

describe('a card', () => {
  it('shows its values and, to operators, its buttons', () => {
    const body = mount(CardBody, {
      props: { engine: fakeEngine([CARD, AGV]), entityId: 'card-1', version: 0, operateIn: 'yard' },
    })
    expect(body.find('.content').html()).toContain('<p>81%</p>')
    const buttons = body.findAll('button')
    expect(buttons.map((b) => [b.text(), b.attributes('disabled') !== undefined])).toEqual([
      ['Stop agv-01', false],
      ['stop', true], // agv-09 is not in the view
    ])
    expect(buttons[1]!.attributes('title')).toBe('agv-09 is not in this view now')

    const viewer = mount(CardBody, {
      props: { engine: fakeEngine([CARD, AGV]), entityId: 'card-1', version: 0, operateIn: null },
    })
    expect(viewer.findAll('button')).toHaveLength(0)
  })

  it('stands over its place on the map, folds, and opens its window', async () => {
    const card = mount(MapCard, {
      props: { engine: fakeEngine([CARD, AGV]), entityId: 'card-1', version: 0 },
    })
    const box = card.element as HTMLElement
    expect(box.style.transform).toBe('translate(100px, 80px) translate(-50%, calc(-100% - 14px))')
    expect(box.style.width).toBe('240px')
    expect(card.get('header strong').text()).toBe('Fleet')
    await card.get('button[name=card-fold]').trigger('click')
    expect(card.classes()).toContain('folded')
    await card.get('button[name=card-open]').trigger('click')
    expect(card.emitted('open')).toEqual([['card-1']])

    const far = mount(MapCard, {
      props: { engine: fakeEngine([CARD], 2), entityId: 'card-1', version: 0 },
    })
    await far.vm.$nextTick()
    expect(far.classes()).toContain('far')
  })
})
