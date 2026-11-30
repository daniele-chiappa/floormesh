/**
 * What shapes are drawn as, against `contracts/editing/draw-as.json`, which the server's
 * `floormesh.editing.presets` passes too.
 */
import { describe, expect, it } from 'vitest'

import vectors from '../../../../contracts/editing/draw-as.json'
import sources from '../../../../contracts/editing/sources.json'
import { withSource, type DrawingSource } from '../drawing-import'
import { drawnAs, newShape, PRESETS } from '../sketch-layers'

const preset = (id: string) => PRESETS.find((p) => p.id === id)!

describe('drawing as a preset', () => {
  it.each(vectors.new)('a new shape drawn as $preset', ({ preset: id, properties }) => {
    expect(newShape(preset(id))).toEqual(properties)
  })

  it.each(vectors.drawn_as)('a shape drawn again as $preset', (vector) => {
    expect(drawnAs(vector.properties, preset(vector.preset))).toEqual(vector.drawn)
  })
})

describe('a drawing written into a manifest', () => {
  it.each(sources.cases)('$about', (vector) => {
    const written = withSource(
      vector.manifest as Record<string, unknown> | null,
      sources.site,
      vector.floor,
      vector.source as DrawingSource,
      vector.draw_every_layer,
      vector.north,
    )
    expect(written).toEqual(vector.written)
  })
})
