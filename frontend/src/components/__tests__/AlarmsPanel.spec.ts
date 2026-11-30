import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { AlarmDetail } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import { alarm } from '@/lib/__tests__/alarm-fixtures'
import { alarmsFocus } from '@/lib/alarms'
import AlarmsPanel from '../AlarmsPanel.vue'

afterEach(() => {
  vi.unstubAllGlobals()
  setLocale('en', false)
  document.body.innerHTML = ''
})

/** An alarm acknowledged with a note, and its journal and notifications. */
const TAKEN = alarm('a2', {
  priority: 'medium',
  acknowledged: true,
  acknowledged_by: 'Operator',
  note: 'changing the battery',
})
const DETAIL: AlarmDetail = {
  alarm: TAKEN,
  journal: [
    { ts: '2026-09-29T07:00:00Z', action: 'raised', actor: null, note: null, data: {} },
    {
      ts: '2026-09-29T07:00:05Z',
      action: 'notified',
      actor: null,
      note: null,
      data: { channel: 'control-room', level: 1 },
    },
    {
      ts: '2026-09-29T07:01:00Z',
      action: 'acknowledged',
      actor: 'Operator',
      note: 'changing the battery',
      data: {},
    },
  ],
  notifications: [
    {
      channel: 'control-room',
      level: 1,
      attempts: 1,
      delivered_at: '2026-09-29T07:00:05Z',
      failed_at: null,
      last_error: null,
    },
  ],
}

/** The panel with a waiting alarm and one acknowledged, its journal served. */
async function withJournal() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(DETAIL)),
  )
  const panel = mount(AlarmsPanel, {
    props: { alarms: [alarm('a1'), TAKEN], view: 'plant', canAcknowledge: true, canShelve: true },
  })
  await panel.get('[data-alarm="a2"] button[name=details]').trigger('click')
  await flushPromises()
  return panel
}

describe('the Alarms panel', () => {
  it('acknowledges an alarm with a note', async () => {
    const answered = alarm('a1', { acknowledged: true, note: 'on my way' })
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
      Response.json(answered),
    )
    vi.stubGlobal('fetch', fetch)
    const panel = mount(AlarmsPanel, {
      props: { alarms: [alarm('a1')], view: 'plant', canAcknowledge: true, canShelve: true },
    })
    expect(panel.find('[data-alarm="a1"]').attributes('data-waiting')).toBe('')
    await panel.find('button[name=acknowledge]').trigger('click')
    await panel.find('input[name=note]').setValue('on my way')
    await panel.find('form').trigger('submit')
    await flushPromises()
    const [url, init] = fetch.mock.calls[0]!
    expect(url).toBe('/api/views/plant/alarms/a1/acknowledge')
    expect(JSON.parse(init!.body as string)).toEqual({ note: 'on my way' })
    expect(panel.emitted('changed')?.[0]).toEqual([answered])
    // Said to screen readers: the list changes silently.
    const said = panel.get('[data-said]')
    expect(said.attributes('role')).toBe('status')
    expect(said.text()).toBe(`Acknowledged: ${alarm('a1').title}`)
  })

  it('offers only what people may do', () => {
    const readOnly = mount(AlarmsPanel, {
      props: { alarms: [alarm('a1')], view: 'plant', canAcknowledge: false, canShelve: true },
    })
    expect(readOnly.find('button[name=acknowledge]').exists()).toBe(false)
    expect(readOnly.find('button[name=shelve]').exists()).toBe(true)
    const shared = mount(AlarmsPanel, {
      props: { alarms: [alarm('a1')], view: null, canAcknowledge: true, canShelve: true },
    })
    expect(shared.find('.actions').exists()).toBe(false)
  })

  it('tells an alarm’s journal and where it was told', async () => {
    const panel = await withJournal()
    const taken = panel.get('[data-alarm="a2"]')
    expect(taken.get('.state').text()).toBe('active, acknowledged by Operator')
    expect(taken.get('.note').text()).toBe('“changing the battery”')
    const lines = taken.findAll('.journal li').map((li) => li.text().replace(/^.*?(AM|PM) /, ''))
    expect(lines).toEqual([
      'raised',
      'notified control-room',
      'acknowledged by Operator: changing the battery',
    ])
    expect(taken.get('.notified').text()).toBe('Told: control-room (level 1, delivered)')
  })

  it('says a priority by its edge, its name in the theme’s text on its surface (WCAG 1.4.3)', () => {
    const panel = mount(AlarmsPanel, {
      props: { alarms: [alarm('a1')], view: 'plant', canAcknowledge: true, canShelve: true },
    })
    const badge = panel.get('.priority')
    expect(badge.text()).toBe('high')
    expect(badge.attributes('title')).toBe('high priority')
    const style = badge.attributes('style') ?? ''
    expect(style).toMatch(/border-color/)
    expect(style).not.toMatch(/background/) // white on a priority's colour was too faint
  })

  it('leads the keyboard to the first waiting alarm’s Acknowledge, else to its first control', () => {
    const alarms = [alarm('a0', { acknowledged: true }), alarm('a1'), alarm('a3')]
    const props = { alarms, view: 'plant', canAcknowledge: true, canShelve: true }
    const panel = mount(AlarmsPanel, { props, attachTo: document.body })
    const target = alarmsFocus(panel.element.parentElement)
    expect(target).toBe(panel.get('[data-alarm="a1"] button[name=acknowledge]').element)
    // Who may not acknowledge reaches the first alarm's subject, which shows it on the map.
    const reading = mount(AlarmsPanel, {
      props: { ...props, canAcknowledge: false, canShelve: false },
      attachTo: document.body,
    })
    expect(alarmsFocus(reading.element)).toBe(reading.get('[data-alarm="a0"] .subject').element)
    expect(alarmsFocus(null)).toBeNull()
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const panel = await withJournal()
    const waiting = panel.get('[data-alarm="a1"]')
    expect(waiting.get('.priority').text()).toBe('alta')
    expect(waiting.get('.priority').attributes('title')).toBe('Priorità alta')
    expect(waiting.get('.subject').attributes('title')).toBe('Mostra wb-1 sulla mappa')
    expect(waiting.get('.state').text()).toBe('attivo, non preso in carico')
    expect(waiting.get('button[name=acknowledge]').text()).toBe('Prendi in carico')
    expect(waiting.get('button[name=silence]').text()).toBe('Silenzia')
    expect(waiting.get('button[name=silence]').attributes('title')).toBe(
      'Silenzia le sue sirene senza prenderlo in carico',
    )
    await waiting.get('button[name=shelve]').trigger('click')
    expect(waiting.findAll('select[name=shelve-for] option').map((o) => o.text())).toEqual([
      '…',
      '15 minuti',
      '30 minuti',
      '1 ora',
      '4 ore',
      '8 ore',
    ])
    expect(waiting.get('label.shelving').text()).toContain('Sospendi per')

    const taken = panel.get('[data-alarm="a2"]')
    expect(taken.get('.state').text()).toBe('attivo, preso in carico da Operator')
    expect(taken.get('.note').text()).toBe('«changing the battery»')
    expect(taken.get('button[name=details]').text()).toBe('Registro')
    const lines = taken.findAll('.journal li').map((li) => li.text().replace(/^\S+ /, ''))
    expect(lines).toEqual([
      'scattato',
      'notificato su control-room',
      'preso in carico da Operator: changing the battery',
    ])
    expect(taken.get('.notified').text()).toBe('Notificato a: control-room (livello 1, recapitata)')
    await waiting.get('button[name=acknowledge]').trigger('click')
    expect(waiting.get('input[name=note]').attributes('placeholder')).toBe(
      'Cosa si sta facendo (facoltativo)',
    )
  })
})
