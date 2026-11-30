import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { WidgetLibrary, type Engine } from '@floormesh/engine'
import { entity, widget } from '@floormesh/engine/fixtures'
import type { LiveEntity, WidgetInfo } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import CardEditor from '../CardEditor.vue'

const AGV_WIDGET = {
  id: 'agv-generic',
  version: '0.1.0',
  name: 'AGV',
  match: { kind: 'agv', tags_any: [], where: null },
  parts: [],
  spec: {
    id: 'agv-generic',
    match: { kind: 'agv', tags_any: [], where: null },
    attributes_schema: {},
    actions: [
      { id: 'stop', label: 'Stop' },
      { id: 'resume', label: 'Resume' },
    ],
  },
  meshes: {},
  assets: {},
} as unknown as WidgetInfo

const CARD = entity('card-1', 10, 10, '2026-10-03T08:00:00Z', {
  kind: 'card',
  manual: true,
  attributes: {
    title: 'Fleet',
    template: '<p>{{values.battery}}%</p>',
    sources: {
      battery: { entity: 'agv-01', path: 'attributes.battery' },
      queue: { integration: 'wms', result: 'count', args: { line: 3 } },
    },
    buttons: [{ entity: 'agv-01', action: 'stop' }],
  } as never,
  values: { battery: 80, queue: 12 } as never,
  widget: widget({ widget: 'card' }),
})
const AGV = entity('agv-01', 12, 10, '2026-10-03T08:00:00Z', { attributes: { battery: 81 } })
const PERSON = entity('person-1', 1, 1, '2026-10-03T08:00:00Z', { kind: 'person' })

function mountEditor() {
  const entities = new Map<string, LiveEntity>([CARD, AGV, PERSON].map((e) => [e.id, e]))
  const engine = {
    entity: (id: string) => entities.get(id),
    model: { entities: new Map([...entities].map(([id, e]) => [id, { entity: e }])) },
  } as unknown as Engine
  const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
    Response.json({ entity: {}, revision: 3 }),
  )
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(CardEditor, {
    props: {
      engine,
      entityId: 'card-1',
      version: 0,
      view: 'yard',
      widgets: WidgetLibrary.from([AGV_WIDGET], {}),
    },
  })
  return { wrapper, fetch }
}

const preview = (wrapper: ReturnType<typeof mountEditor>['wrapper']) =>
  wrapper.get('.preview .content').html()

describe("a card's editor", () => {
  afterEach(() => vi.unstubAllGlobals())

  it('starts from the card, and previews it from what the view shows', async () => {
    const { wrapper } = mountEditor()
    expect((wrapper.get('input[name=card-title]').element as HTMLInputElement).value).toBe('Fleet')
    expect(wrapper.findAll('.source').map((s) => s.attributes('data-source'))).toEqual([
      'battery',
      'queue',
    ])
    expect(preview(wrapper)).toContain('<p>81%</p>') // the AGV as the view shows it now
    expect(wrapper.get('.preview .buttons').text()).toBe('Stop')
    expect(wrapper.text()).not.toContain('Asked once saved') // queue: its last answer

    await wrapper.get('textarea[name=card-template]').setValue('<p>{{values.queue}} boxes</p>')
    expect(preview(wrapper)).toContain('<p>12 boxes</p>')
    await wrapper.findAll('input[name=source-result]')[0]!.setValue('waiting')
    expect(preview(wrapper)).toContain('<p> boxes</p>')
    expect(wrapper.get('.preview .muted').text()).toBe('Asked once saved: queue')

    // People are never read, and are not offered.
    expect(wrapper.findAll('datalist option').map((o) => o.attributes('value'))).toEqual(['agv-01'])
  })

  it('saves the rows as the card, once nothing is wrong with them', async () => {
    const { wrapper, fetch } = mountEditor()
    await wrapper.get('button[name=source-add]').trigger('click')
    const rows = wrapper.findAll('.source')
    await rows[2]!.get('input[name=source-name]').setValue('shift')
    await rows[2]!.get('select[name=source-kind]').setValue('value')
    await wrapper.findAll('.source')[2]!.get('input[name=source-value]').setValue('Morning')
    expect(wrapper.get('.problems').text()).toContain('shift: its value is not JSON')
    expect(wrapper.get('button[name=card-save]').attributes('disabled')).toBeDefined()
    await wrapper.findAll('.source')[2]!.get('input[name=source-value]').setValue('"Morning"')

    await wrapper.get('button[name=button-add]').trigger('click')
    const actions = wrapper.findAll('select[name=button-action]')[1]!
    await wrapper.findAll('input[name=button-entity]')[1]!.setValue('agv-01')
    expect(actions.findAll('option').map((o) => o.text())).toEqual(['…', 'Stop', 'Resume'])
    await actions.setValue('resume')
    await wrapper.findAll('input[name=button-label]')[1]!.setValue('Go on')

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const [url, init] = fetch.mock.calls[0]!
    expect(url).toBe('/api/views/yard/entities/card-1')
    expect(JSON.parse(String(init?.body))).toEqual({
      attributes: {
        title: 'Fleet',
        template: '<p>{{values.battery}}%</p>',
        sources: {
          battery: { entity: 'agv-01', path: 'attributes.battery' },
          queue: { integration: 'wms', result: 'count', args: { line: 3 } },
          shift: { value: 'Morning' },
        },
        buttons: [
          { entity: 'agv-01', action: 'stop' },
          { entity: 'agv-01', action: 'resume', label: 'Go on' },
        ],
      },
    })
    expect(wrapper.emitted('saved')).toEqual([['Card saved.']])
  })
})

describe("a card's editor, in Italian", () => {
  afterEach(() => {
    setLocale('en', false)
    vi.unstubAllGlobals()
  })

  it('names its fields and says what is wrong in Italian', async () => {
    setLocale('it', false)
    const { wrapper, fetch } = mountEditor()
    expect(wrapper.findAll('legend').map((l) => l.text())).toEqual(['Sorgenti', 'Pulsanti'])
    expect(wrapper.find('small').text()).toBe('Mustache su title e values.…')
    expect(wrapper.get('textarea[name=card-template]').attributes('placeholder')).toBe(
      '<p>{{values.queue}} scatole</p> (vuoto: i valori, uno per riga)',
    )
    expect(
      wrapper
        .get('select[name=source-kind]')
        .findAll('option')
        .map((o) => o.text()),
    ).toEqual(["un'entità", "un'integrazione", 'un valore'])
    expect(wrapper.get('input[name=source-name]').attributes('aria-label')).toBe('Nome')
    expect(wrapper.get('button[name=source-add]').text()).toBe('Aggiungi una sorgente')
    await wrapper.findAll('input[name=source-result]')[0]!.setValue('waiting')
    expect(wrapper.get('.preview .muted').text()).toBe('Chiesti dopo il salvataggio: queue')
    await wrapper.get('button[name=source-add]').trigger('click')
    expect(wrapper.get('.problems').text()).toBe('Una sorgente ha bisogno di un nome.')
    await wrapper.findAll('input[name=source-name]')[2]!.setValue('battery')
    expect(wrapper.get('.problems').text()).toBe('Due sorgenti si chiamano battery.')
    await wrapper.findAll('.source')[2]!.get('button[name=source-remove]').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetch).toHaveBeenCalled()
    expect(wrapper.emitted('saved')).toEqual([['Scheda salvata.']])
  })
})
