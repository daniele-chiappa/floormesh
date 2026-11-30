import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'
import {
  blankManifest,
  floorSketch,
  parseYaml,
  SKETCH_LAYER_RULES,
  starterManifest,
  toYaml,
  validate,
} from '../documents'

describe('documents', () => {
  afterEach(() => setLocale('en', false))

  it('read YAML with 1.2 core types, like the backend', () => {
    expect(parseYaml('on: yes\nday: 2026-09-26\nn: 3').value).toEqual({
      on: 'yes',
      day: '2026-09-26',
      n: 3,
    })
    expect(parseYaml('a: [1').error).toBeTruthy()
  })

  it('check view definitions against the published schema', () => {
    expect(validate('ViewSpec', { id: 'v', title: 'V', maps: ['demo'] })).toEqual([])
    const problems = validate('ViewSpec', {
      id: 'Bad Id',
      title: 'V',
      maps: [],
      colour: 'red',
      privacy: { persons: 'everyone' },
    })
    const paths = problems.map((p) => p.path)
    expect(paths).toEqual(expect.arrayContaining(['id', 'maps', 'colour', 'privacy.persons']))
    expect(problems.find((p) => p.path === 'colour')?.message).toBe('unknown field')
    expect(validate('ViewSpec', { title: 'V', maps: ['demo'] })).toEqual([
      { path: 'id', message: 'required' },
    ])
  })

  it('start a site manifest from uploaded files', () => {
    const text = starterManifest({
      site: 'warehouse-b',
      title: 'Warehouse B',
      floor: 'B1',
      floorName: 'Ground floor',
      files: ['maps/b.svg'],
      units: 'm',
    })
    const manifest = parseYaml(text).value as {
      floors: { id: string; sources: { file: string }[] }[]
    }

    expect(validate('SiteManifest', manifest)).toEqual([])
    expect(manifest.floors[0]!.id).toBe('B1')
    expect(manifest.floors[0]!.sources[0]!.file).toBe('maps/b.svg')
    expect(parseYaml(toYaml(manifest)).value).toEqual(manifest)
  })

  it('start a map from scratch: floors without drawings, a floor rectangle in each sketch', () => {
    const floors = [
      { id: 'F0', name: 'Ground floor', elevation: 0, width: 40, depth: 25 },
      { id: 'F1', elevation: 4, width: 20, depth: 25 },
    ]
    const manifest = blankManifest({ site: 'new-site', title: 'New site', floors })

    expect(validate('SiteManifest', manifest)).toEqual([])
    expect(manifest.floors[1]).toEqual({ id: 'F1', elevation: 4, sources: [] })
    expect(SKETCH_LAYER_RULES.map((r) => r.generator)).toContain('fixture')
    expect(SKETCH_LAYER_RULES[SKETCH_LAYER_RULES.length - 1]!.match).toBe('.*')
    const sketch = floorSketch(floors[0]!)
    expect(validate('SketchDocument', sketch)).toEqual([])
    expect(sketch.features![0]!.properties).toEqual({
      layer: 'floor',
      generator: 'floor',
      id: 'f0-floor',
    })
  })

  it("say a document's problems in the person's language: Ajv's English in English", () => {
    const bad = { id: 'Bad Id', title: '', maps: 'demo', mode: 'flat', colour: 'red' }
    const byPath = () =>
      Object.fromEntries(validate('ViewSpec', bad).map((p) => [p.path, p.message]))
    expect(byPath()).toMatchObject({
      id: 'must match pattern "^[a-z0-9][a-z0-9._-]*$"',
      title: 'must NOT have fewer than 1 characters',
      maps: 'must be array',
      mode: 'must be equal to one of the allowed values',
      colour: 'unknown field',
    })
    expect(validate('ViewSpec', { id: 'v', title: 'x'.repeat(201), maps: ['demo'] })).toEqual([
      { path: 'title', message: 'must NOT have more than 200 characters' },
    ])

    setLocale('it', false)
    expect(byPath()).toMatchObject({
      id: "deve corrispondere all'espressione regolare «^[a-z0-9][a-z0-9._-]*$»",
      title: 'deve avere almeno 1 carattere',
      maps: 'deve essere una lista',
      mode: 'deve essere uno dei valori ammessi',
      colour: 'campo sconosciuto',
    })
    expect(validate('ViewSpec', { id: 'v', title: 'x'.repeat(201), maps: ['demo'] })).toEqual([
      { path: 'title', message: 'deve avere al massimo 200 caratteri' },
    ])
    expect(validate('ViewSpec', { title: 'V', maps: ['demo'] })).toEqual([
      { path: 'id', message: 'obbligatorio' },
    ])
  })
})
