import { describe, expect, it } from 'vitest'

import type { DrawingAnalysis, DrawingEstimate, LayerFacts } from '@floormesh/contracts'

import { DEFAULT_LAYER_RULES, validate } from '../documents'
import {
  aciColor,
  choicesFrom,
  defaultChoices,
  exactName,
  exactly,
  northFromPoints,
  siteNorth,
  sourceFrom,
  weight,
  withSource,
  type ImportChoices,
} from '../drawing-import'

const layer = (name: string, state: LayerFacts['state'] = 'shown'): LayerFacts => ({
  name,
  color: 7,
  state,
  entities: { LINE: 1 },
  references: 0,
  extents: null,
})

const analysis: DrawingAnalysis = {
  file: 'maps/plant.dxf',
  version: 'AC1032',
  units: 'mm',
  extents: { min: [0, 0], max: [100_000, 50_000] },
  layers: [
    layer('WALLS'),
    layer('RACKS'),
    layer('FURN'),
    layer('OLD (2008)'),
    layer('CONSTRUCTION', 'off'),
  ],
  blocks: [],
  warnings: [],
}

const choices = (changes: Partial<ImportChoices> = {}): ImportChoices => ({
  ...defaultChoices(analysis),
  ...changes,
})

describe('the import assistant', () => {
  it('names one layer or block exactly, whatever its characters, and reads the name back', () => {
    const pattern = exactly('OLD (2008)')

    expect(pattern).toBe('(?i)^OLD \\(2008\\)$')
    expect(exactName(pattern)).toBe('OLD (2008)')
    expect(exactName('(?i)^zone[:_-]')).toBeNull() // a pattern of its own
    expect(exactName('^WALLS$')).toBeNull() // case not ignored: not written by the assistant
  })

  it('proposes what CAD shows, lightened as a plant drawing usually needs', () => {
    expect(sourceFrom(choices(), analysis)).toEqual({
      file: 'maps/plant.dxf',
      units: 'mm',
      skip_hidden: true,
      merge: true,
      simplify: 0.005,
      min_size: 0.03,
    })
  })

  it('writes the shorter list: layers left out, or those kept', () => {
    const few = sourceFrom(choices({ leftOut: ['FURN'] }), analysis)
    const most = sourceFrom(choices({ leftOut: ['FURN', 'RACKS', 'OLD (2008)'] }), analysis)

    expect(few.layers).toEqual({ exclude: ['(?i)^FURN$'] })
    // Of the shown layers only the walls stay; the layer CAD hides goes with skip_hidden.
    expect(most.layers).toEqual({ include: ['(?i)^WALLS$'] })
  })

  it('writes block rules, a crop smaller than the drawing and the placement', () => {
    const source = sourceFrom(
      choices({
        blocks: { 'scaffale 2700': 'footprint', muletto: 'drop', porta: 'explode' },
        crop: { min: [10_000, -5_000], max: [90_000, 45_000] },
        offset: [12.5, 0],
        rotation: -113.42,
      }),
      analysis,
    )
    const whole = sourceFrom(choices({ crop: { min: [-1, -1], max: [100_001, 50_001] } }), analysis)

    expect(source.blocks).toEqual([
      { match: '(?i)^muletto$', action: 'drop' },
      { match: '(?i)^scaffale 2700$', action: 'footprint' },
    ])
    expect(source.crop).toEqual([
      [10_000, -5_000],
      [90_000, 45_000],
    ])
    expect(source.offset).toEqual([12.5, 0])
    expect(source.rotation).toBe(-113.42)
    expect(whole.crop).toBeUndefined() // all of the drawing: no crop
  })

  it('reads its own choices back from a source it wrote', () => {
    const made = choices({
      leftOut: ['FURN'],
      blocks: { muletto: 'drop' },
      crop: { min: [10, 20], max: [30, 40] },
      simplifyMm: 2,
      minSizeCm: 0,
    })
    const kept = choices({ leftOut: ['CONSTRUCTION', 'FURN', 'OLD (2008)', 'RACKS'] })

    expect(choicesFrom(sourceFrom(made, analysis), analysis)).toEqual({
      choices: made,
      unknown: [],
    })
    // Written as the layers kept: read back as every other layer left out.
    expect(choicesFrom(sourceFrom(kept, analysis), analysis).choices.leftOut).toEqual(kept.leftOut)
  })

  it('tells what in a source written by hand it cannot show', () => {
    const { unknown } = choicesFrom(
      {
        file: 'maps/plant.dxf',
        layers: { exclude: ['(?i)^FURN$', '(?i)furn'] },
        blocks: [{ match: '^RACK', action: 'footprint' }],
      },
      analysis,
    )

    expect(unknown).toEqual(['layers.exclude: (?i)furn', 'blocks: ^RACK'])
  })

  it('starts a manifest with the default layer rules, which draw every layer', () => {
    const manifest = withSource(
      null,
      { id: 'plant', title: 'Plant' },
      { id: 'A', name: 'Halls' },
      { file: 'maps/plant.dxf', units: 'mm' },
      true,
    )

    expect(manifest).toEqual({
      site: 'plant',
      title: 'Plant',
      floors: [
        {
          id: 'A',
          name: 'Halls',
          elevation: 0,
          sources: [{ file: 'maps/plant.dxf', units: 'mm' }],
        },
      ],
      layer_rules: DEFAULT_LAYER_RULES,
    })
    expect(validate('SiteManifest', manifest)).toEqual([])
  })

  it("replaces a floor's source of the same file, keeping what it does not manage", () => {
    const before = {
      site: 'plant',
      floors: [
        {
          id: 'A',
          sources: [
            { file: 'maps/plant.dxf', units: 'mm', blocks_as_points: ['(?i)^a-door$'] },
            { file: 'maps/layout.svg' },
          ],
        },
      ],
      layer_rules: [{ match: '(?i)^walls$', generator: 'wall' }],
    }

    const after = withSource(
      before,
      { id: 'plant', title: 'Plant' },
      { id: 'A' },
      { file: 'maps/plant.dxf', units: 'mm', skip_hidden: true },
      true,
    )

    expect(after.floors).toEqual([
      {
        id: 'A',
        sources: [
          {
            blocks_as_points: ['(?i)^a-door$'],
            file: 'maps/plant.dxf',
            units: 'mm',
            skip_hidden: true,
          },
          { file: 'maps/layout.svg' },
        ],
      },
    ])
    // No rule drew the other layers: one is added, last, as asked.
    expect(after.layer_rules).toEqual([
      { match: '(?i)^walls$', generator: 'wall' },
      { match: '.*', generator: 'passthrough' },
    ])
    expect(validate('SiteManifest', after)).toEqual([])
  })

  it('weighs an estimate against what the editor draws fluidly', () => {
    const estimate = (primitives: number, megabytes: number): DrawingEstimate => ({
      shapes: primitives,
      skipped: {},
      primitives,
      vertices: primitives * 4,
      scene_bytes: megabytes * 1024 * 1024,
      warnings: [],
    })

    expect(weight(estimate(17_000, 5.7))).toBe('light')
    expect(weight(estimate(40_000, 6))).toBe('heavy')
    expect(weight(estimate(212_000, 68))).toBe('too-heavy')
  })

  it("shows CAD's colour indexes as colours", () => {
    expect(aciColor(1)).toBe('#ff0000')
    expect(aciColor(7)).toBe('currentColor')
    expect(aciColor(250)).toBe('rgb(51, 51, 51)')
    expect(aciColor(10)).toBe('rgb(255, 0, 0)')
    expect(aciColor(130)).toBe('rgb(0, 255, 255)')
  })
})

describe("the assistant's north (ADR-0059)", () => {
  it("takes north from a drawing's arrow and turns it as the drawing is turned", () => {
    expect(northFromPoints([0, 0], [0, 10])).toBe(0) // pointing up
    expect(northFromPoints([5, 5], [0, 5])).toBe(90) // pointing left: a quarter turn
    expect(northFromPoints([0, 0], [10, -10])).toBe(-135)
    expect(siteNorth(choices({ north: 113.42, rotation: 0 }))).toBe(113.42)
    expect(siteNorth(choices({ north: 113.42, rotation: 90 }))).toBe(-156.58)
    expect(siteNorth(choices({ north: null }))).toBeNull()
  })

  it('writes the site north in the manifest and reads it back on the drawing', () => {
    const made = choices({ north: 20, rotation: 30 })
    const manifest = withSource(
      null,
      { id: 'plant', title: 'Plant' },
      { id: 'A' },
      sourceFrom(made, analysis),
      true,
      siteNorth(made),
    )

    expect(manifest.north).toBe(50)
    expect(validate('SiteManifest', manifest)).toEqual([])
    expect(choicesFrom(sourceFrom(made, analysis), analysis, 50).choices.north).toBe(20)
  })
})
