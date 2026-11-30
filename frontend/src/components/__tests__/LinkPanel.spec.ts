import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import type { Engine, WidgetLibrary } from '@floormesh/engine'
import { CABLE, entity } from '@floormesh/engine/fixtures'
import type { LiveLink } from '@floormesh/contracts'

import LinkPanel from '../LinkPanel.vue'

function engineWith(link: LiveLink | undefined): Engine {
  const switch1 = entity('SW1', 2, 1, '2026-10-02T10:00:00Z', {
    kind: 'switch',
    attributes: { ports: { 'Gi1/0/3': { status: 'down' } } },
  })
  return {
    link: (id: string) => (id === link?.id ? link : undefined),
    entity: (id: string) => (id === 'SW1' ? switch1 : undefined),
  } as unknown as Engine
}

function panel(link: LiveLink | undefined, options: { canEdit?: boolean; widgets?: object } = {}) {
  return mount(LinkPanel, {
    props: {
      engine: engineWith(link),
      linkId: 'C-12',
      widgets: options.widgets as WidgetLibrary | undefined,
      version: 0,
      canEdit: options.canEdit ?? false,
    },
  })
}

describe('LinkPanel', () => {
  it('shows the ends with their ports, and opens their windows', async () => {
    const wrapper = panel(CABLE, { canEdit: true })

    expect(wrapper.find('.summary').text()).toContain('16.1 m')
    const a = wrapper.find('[data-end=A]')
    expect(a.find('.port').text()).toBe('Gi1/0/3')
    expect(a.find('.port-state').attributes('data-status')).toBe('down')
    expect(wrapper.find('.attributes').text()).toContain('category6A')
    await a.find('button').trigger('click')
    await wrapper.find('button[name=edit-route]').trigger('click')
    expect(wrapper.emitted('openEntity')).toEqual([['SW1']])
    expect(wrapper.emitted('edit')).toEqual([['C-12']])
  })

  it("draws the link widget's popup when it has one, and no route editing without links:edit", () => {
    const templated = {
      ...CABLE,
      widget: { ...CABLE.widget, templates: { popup: 'popup.html' } },
    }
    const widgets = {
      file: (widget: string, name: string) =>
        widget === 'ethernet-cable' && name === 'popup.html'
          ? '<p>{{name}}: {{a.label}} {{a.port}} is {{a.port_state.status}}<script>x()</script></p>'
          : undefined,
    }
    const wrapper = panel(templated, { widgets })

    expect(wrapper.find('.template').html()).toContain('<p>Patch 3-12: SW1 Gi1/0/3 is down</p>')
    expect(wrapper.find('.summary').exists()).toBe(false)
    expect(wrapper.find('button[name=edit-route]').exists()).toBe(false)
  })

  it('says when the link left the view', () => {
    expect(panel(undefined).find('.gone').exists()).toBe(true)
  })
})
