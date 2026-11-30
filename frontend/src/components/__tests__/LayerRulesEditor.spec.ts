import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { RuleDraft } from '@/api/mapping'
import type { GeneratorInfo, RuleTestResult } from '@floormesh/contracts'
import { setLocale } from '@/i18n'
import LayerRulesEditor from '../LayerRulesEditor.vue'

const GENERATORS: GeneratorInfo[] = [
  {
    name: 'wall',
    description: 'Walls',
    params_schema: {
      properties: { height: { default: 3, title: 'Height', type: 'number' } },
      type: 'object',
    },
  },
  { name: 'zone', description: 'Zones', params_schema: { properties: {}, type: 'object' } },
]

const RESULT: RuleTestResult = {
  problems: [{ rule: 2, problem: 'match: invalid regular expression' }],
  layers: [
    { layer: 'A-WALL', rule: 1, generator: 'wall', params: { height: 4 }, problem: null },
    { layer: 'notes', rule: null, generator: null, params: {}, problem: null },
  ],
}

describe('the layer rules editor', () => {
  afterEach(() => {
    setLocale('en', false)
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('tries the rules on the server and shows matches and problems', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () =>
      Response.json(RESULT),
    )
    vi.stubGlobal('fetch', fetch)
    const rules: RuleDraft[] = [
      { match: '(?i)^a-wall$', generator: 'wall', params: { height: 4 } },
      { match: '(unclosed', generator: 'zone' },
    ]
    const wrapper = mount(LayerRulesEditor, {
      props: {
        rules,
        layers: [
          { name: 'A-WALL', count: 9 },
          { name: 'notes', count: 2 },
        ],
        generators: GENERATORS,
      },
    })
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()

    const [url, init] = fetch.mock.calls[0]!
    expect(url).toBe('/api/mapping/layer-rules/test')
    expect(JSON.parse(String(init!.body))).toEqual({
      rules: [
        { match: '(?i)^a-wall$', generator: 'wall', params: { height: 4 } },
        { match: '(unclosed', generator: 'zone', params: {} },
      ],
      layers: ['A-WALL', 'notes'],
    })
    expect(wrapper.text()).toContain('match: invalid regular expression')
    expect(wrapper.text()).toContain('1 layer(s) match no rule')
    expect(wrapper.find('table.layers').text()).toContain('none: skipped')
  })

  it('edits, moves and removes rules, with typed parameters', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ problems: [], layers: [] })),
    )
    const rules: RuleDraft[] = [
      { match: '^walls$', generator: 'wall' },
      { match: '^zone$', generator: 'zone' },
    ]
    const wrapper = mount(LayerRulesEditor, {
      props: { rules, layers: [], generators: GENERATORS },
    })
    const updates = () => wrapper.emitted('update:rules')!.map(([r]) => r as RuleDraft[])

    await wrapper.get('input[name=rule-1-match]').setValue('(?i)^walls?$')
    expect(updates()[0]![0]!.match).toBe('(?i)^walls?$')

    await wrapper.findAll('button[title=Down]')[0]!.trigger('click')
    expect(updates()[1]!.map((r) => r.generator)).toEqual(['zone', 'wall'])

    await wrapper.findAll('button.link')[0]!.trigger('click') // the parameters of rule 1
    await wrapper.get('input[name=rule-1-height]').setValue('4.5')
    expect(updates()[2]![0]!.params).toEqual({ height: 4.5 })

    await wrapper.findAll('button[title=Remove]')[1]!.trigger('click')
    expect(updates()[3]!.map((r) => r.match)).toEqual(['^walls$'])
  })

  it('speaks Italian, with counts as Italian writes them', async () => {
    setLocale('it', false)
    vi.useFakeTimers()
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(RESULT)),
    )
    const wrapper = mount(LayerRulesEditor, {
      props: {
        rules: [{ match: '(?i)^a-wall$', generator: 'wall', params: { height: 4 } }],
        layers: [
          { name: 'A-WALL', count: 25000 },
          { name: 'notes', count: 2 },
        ],
        generators: GENERATORS,
      },
    })
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()

    expect(wrapper.findAll('table.rules th').map((th) => th.text())).toEqual([
      '#',
      'Nomi dei layer (espressione regolare)',
      'Generatore',
      'Parametri',
      '',
    ])
    expect(wrapper.get('button[title="Giù"]').attributes('aria-label')).toBe('Giù')
    expect(wrapper.text()).toContain(
      'Layer che non corrispondono a nessuna regola: 1. Resteranno fuori.',
    )
    const rows = wrapper.findAll('table.layers tbody tr').map((tr) => tr.text())
    expect(rows[0]).toContain('25.000')
    expect(rows[1]).toContain('nessuna: resta fuori')

    await wrapper.findAll('button.link')[0]!.trigger('click') // the parameters of rule 1
    expect(wrapper.get('tr.params p.muted').text()).toBe(
      'Anche i gruppi con nome dell’espressione, come (?P<type>\\w+), diventano parametri.',
    )
  })
})
