import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'

import type { Fallback, MeshGeneratorInfo } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import ProceduralModelForm from '../widgets/ProceduralModelForm.vue'

const CABINET: MeshGeneratorInfo = {
  name: 'cabinet',
  title: '19-inch cabinet',
  description: 'A cabinet.',
  parts: ['body', 'door', 'leds'],
  params: {
    properties: {
      units: { default: 42, minimum: 6, maximum: 47, type: 'integer', title: 'Units' },
      mount: { default: 'floor', enum: ['floor', 'wall'], type: 'string', title: 'Mount' },
    },
  },
}

function form(fallback: Fallback | null) {
  return mount(ProceduralModelForm, {
    props: { fallback, generators: [CABINET], parts: ['body', 'status'] },
  })
}

function changes(wrapper: ReturnType<typeof form>): (Fallback | null)[] {
  return (wrapper.emitted('change') ?? []).map((e) => e[0] as Fallback | null)
}

describe('the procedural model form', () => {
  it('takes a model as people write it, with its parameters left out', async () => {
    const written = { generator: 'cabinet', parts: { leds: 'status' } } as unknown as Fallback
    const wrapper = form(written)
    expect((wrapper.get('input[name=param-units]').element as HTMLInputElement).value).toBe('42')
    await wrapper.get('input[name=param-units]').setValue('12')
    expect(changes(wrapper)).toEqual([
      { generator: 'cabinet', parts: { leds: 'status' }, params: { units: 12 } },
    ])
  })

  it('picks a generator, and shows its parameters and parts', async () => {
    const empty = form(null)
    await empty.get('select[name=fallback]').setValue('cabinet')
    expect(changes(empty)).toEqual([
      { generator: 'cabinet', params: {}, params_from: null, parts: null },
    ])

    const wrapper = form({ generator: 'cabinet', params: {}, params_from: null, parts: null })
    expect((wrapper.get('input[name=param-units]').element as HTMLInputElement).value).toBe('42')
    expect(wrapper.get('select[name=part-leds]').text()).toContain('body') // unmapped: its body
    await wrapper.get('input[name=param-units]').setValue('24')
    await wrapper.get('input[name=param-from-units]').setValue('attributes.units')
    await wrapper.get('select[name=param-mount]').setValue('wall')
    await wrapper.get('select[name=part-leds]').setValue('status')
    expect(changes(wrapper)).toEqual([
      { generator: 'cabinet', params: { units: 24 }, params_from: null, parts: null },
      { generator: 'cabinet', params: {}, params_from: { units: 'attributes.units' }, parts: null },
      { generator: 'cabinet', params: { mount: 'wall' }, params_from: null, parts: null },
      { generator: 'cabinet', params: {}, params_from: null, parts: { leds: 'status' } },
    ])
  })
})

describe('the procedural model form in Italian', () => {
  afterEach(() => setLocale('en', false))

  it('speaks Italian, and leaves the generator’s own words as they are', () => {
    setLocale('it', false)
    const wrapper = form({ generator: 'cabinet', params: {}, params_from: null, parts: null })
    expect(wrapper.get('label').text()).toContain('Modello 3D procedurale')
    expect(wrapper.get('select[name=fallback] option').text()).toBe('nessuno')
    expect(wrapper.findAll('legend').map((l) => l.text())).toEqual(['Parametri', 'Parti'])
    expect(wrapper.text()).toContain('o dall’entità')
    expect(wrapper.get('input[name=param-from-units]').attributes('placeholder')).toBe(
      'es. attributes.units',
    )
    expect(wrapper.text()).toContain('Units') // the generator's title of its parameter
    expect(wrapper.get('fieldset.parts').text()).toContain('leds si disegna come')
    const bare = mount(ProceduralModelForm, {
      props: {
        fallback: { generator: 'cabinet', params: {}, params_from: null, parts: null },
        generators: [CABINET],
        parts: ['status'],
      },
    })
    expect(bare.get('select[name=part-door] option').text()).toBe('nessuna parte (il suo colore)')
  })
})
