import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'
import { editable, type EditableSpec } from '@/lib/widget-spec'
import WidgetRulesEditor from '../widgets/WidgetRulesEditor.vue'

function spec(): EditableSpec {
  return editable({
    id: 'bin',
    parts: ['body', 'lid'],
    base: { view2d: { icon: 'icon.svg', size: [1, 1] } },
    states: [{ id: 'full', when: "status == 'full'", parts: { lid: { color: '#e24b4a' } } }],
    events: [{ on: 'zone.entered', duration: '10s' }],
  })
}

function editor(start = spec()) {
  return mount(WidgetRulesEditor, {
    props: { spec: start, templates: ['popup.html', 'alarm.html'] },
  })
}

function last(wrapper: ReturnType<typeof editor>): EditableSpec {
  const all = wrapper.emitted('spec') as EditableSpec[][]
  return all[all.length - 1]![0]!
}

describe('the states and events of a widget', () => {
  it('add states with a free id, and style their parts', async () => {
    const wrapper = editor()

    await wrapper.findAll('header button')[0]!.trigger('click')
    expect(last(wrapper).states.map((s) => s.id)).toEqual(['full', 'state'])

    await wrapper.get('select[aria-label="full: effect of lid"]').setValue('blink')
    expect(last(wrapper).states[0]!.parts).toEqual({ lid: { color: '#e24b4a', effect: 'blink' } })
    await wrapper.get('input[aria-label="full: colour of body"]').setValue('#00ff00')
    expect(last(wrapper).states[0]!.parts!.body).toEqual({ color: '#00ff00' })
    await wrapper.get('button[aria-label="reset full: lid as base"]').trigger('click')
    expect(last(wrapper).states[0]!.parts).toEqual({})
  })

  it('make events last until cleared, open popups and switch them', async () => {
    const wrapper = editor()

    await wrapper.get('input[name=event-until]').setValue(true)
    expect(last(wrapper).events[0]).toEqual({ on: 'zone.entered', duration: 'until_cleared' })

    const cleared = last(wrapper)
    await wrapper.setProps({ spec: cleared })
    expect(wrapper.get('input[name=event-clearing]').attributes('placeholder')).toBe(
      'zone.exited (default)',
    )
    await wrapper.get('select[name=event-open]').setValue('popup')
    expect(last(wrapper).events[0]!.auto_open).toBe('popup')

    await wrapper.findAll('[data-event] select')[1]!.setValue('alarm.html')
    expect(last(wrapper).events[0]!.templates).toEqual({ popup: 'alarm.html' })
  })

  it('take any event of the bus, the one they have shown as it is', async () => {
    const wrapper = editor()
    const on = wrapper.get('input[name=event-on]')
    const suggested = wrapper
      .findAll('datalist#widget-event-names option')
      .map((o) => (o.element as HTMLOptionElement).value)

    expect(suggested).toContain('door.forced')
    expect(suggested).toContain('attendance.clock_in')
    await on.setValue('door.forced')
    await on.trigger('change')
    expect(last(wrapper).events[0]!.on).toBe('door.forced')
    await wrapper.setProps({ spec: last(wrapper) })
    expect((wrapper.get('input[name=event-on]').element as HTMLInputElement).value).toBe(
      'door.forced',
    )
  })

  it('reorder and remove rules', async () => {
    const two = spec()
    two.states.push({ id: 'empty', when: "status == 'empty'" })
    const wrapper = editor(two)

    await wrapper.findAll('[data-state="empty"] button[aria-label="Move up"]')[0]!.trigger('click')
    expect(last(wrapper).states.map((s) => s.id)).toEqual(['empty', 'full'])
    await wrapper.get('[data-state="full"] button[aria-label="Remove state"]').trigger('click')
    expect(last(wrapper).states.map((s) => s.id)).toEqual(['empty'])
  })
})

describe('the states and events of a widget, in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('name their fields and choices, and the ↑ button by what it does', async () => {
    setLocale('it', false)
    const wrapper = editor()

    expect(wrapper.findAll('h3').map((h) => h.text())).toEqual(['Stati', 'Eventi'])
    expect(wrapper.findAll('header button').map((b) => b.text())).toEqual([
      'Aggiungi uno stato',
      'Aggiungi un evento',
    ])
    const [up, remove] = wrapper.get('[data-state="full"]').findAll('.tools button')
    expect(up!.text()).toBe('↑')
    expect(up!.attributes('aria-label')).toBe('Sposta su')
    expect(remove!.attributes('aria-label')).toBe('Togli lo stato')
    expect(wrapper.get('[data-event] .tools button').attributes('aria-label')).toBe('Sposta su')
    expect(wrapper.get('button[aria-label="ripristina full: lid come base"]').text()).toBe(
      'ripristina',
    )
    expect(
      wrapper
        .get('select[aria-label="full: effetto di lid"]')
        .findAll('option')
        .map((o) => o.text()),
    ).toEqual(['come base', 'nessuno', 'lampeggia', 'pulsa'])
    expect(
      wrapper
        .get('select[name=event-open]')
        .findAll('option')
        .map((o) => o.text()),
    ).toEqual(['niente', 'la finestra', "l'etichetta"])
    expect(wrapper.get('label.check').text()).toBe('Finché non si annulla')

    await wrapper.get('input[name=event-until]').setValue(true)
    await wrapper.setProps({ spec: last(wrapper) })
    expect(wrapper.get('input[name=event-clearing]').attributes('placeholder')).toBe(
      'zone.exited (predefinito)',
    )
  })
})
