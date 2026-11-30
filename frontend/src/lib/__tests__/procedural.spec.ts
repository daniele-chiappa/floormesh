import { describe, expect, it } from 'vitest'

import type { MeshGeneratorInfo } from '@floormesh/contracts'

import {
  defaultPart,
  paramFields,
  withGenerator,
  withParam,
  withPart,
  withSource,
} from '../procedural'

/** As the server describes `cabinet`-like generators (Pydantic's JSON Schema). */
const GENERATOR: MeshGeneratorInfo = {
  name: 'thing',
  title: 'Thing',
  description: 'A thing.',
  parts: ['body', 'door', 'leds'],
  params: {
    properties: {
      units: {
        default: 42,
        maximum: 47,
        minimum: 6,
        title: 'Units',
        type: 'integer',
        description: 'Rack units.',
      },
      depth: { default: 0.8, exclusiveMinimum: 0, title: 'Depth', type: 'number' },
      size: {
        default: [1, 1, 1],
        maxItems: 3,
        minItems: 3,
        prefixItems: [
          { exclusiveMinimum: 0, type: 'number' },
          { exclusiveMinimum: 0, type: 'number' },
          { exclusiveMinimum: 0, type: 'number' },
        ],
        title: 'Size',
        type: 'array',
      },
      mount: { default: 'floor', enum: ['floor', 'wall'], title: 'Mount', type: 'string' },
      glass: { default: true, title: 'Glass', type: 'boolean' },
      label: { default: null, title: 'Label' },
    },
    title: 'ThingParams',
    type: 'object',
  },
}

describe('procedural models in the studio', () => {
  it('have a field for each parameter of their generator', () => {
    expect(paramFields(GENERATOR)).toEqual([
      {
        name: 'units',
        title: 'Units',
        description: 'Rack units.',
        default: 42,
        kind: 'integer',
        min: 6,
        max: 47,
      },
      { name: 'depth', title: 'Depth', description: null, default: 0.8, kind: 'number', min: 0 },
      {
        name: 'size',
        title: 'Size',
        description: null,
        default: [1, 1, 1],
        kind: 'numbers',
        length: 3,
        min: 0,
      },
      {
        name: 'mount',
        title: 'Mount',
        description: null,
        default: 'floor',
        kind: 'choice',
        options: ['floor', 'wall'],
      },
      { name: 'glass', title: 'Glass', description: null, default: true, kind: 'boolean' },
      { name: 'label', title: 'Label', description: null, default: null, kind: 'text' },
    ])
  })

  it('change their parameters, those from the entity and their parts', () => {
    let fallback = withGenerator('thing')
    expect(fallback).toEqual({ generator: 'thing', params: {}, params_from: null, parts: null })
    fallback = withParam(fallback, 'units', 24)
    fallback = withSource(fallback, 'units', ' attributes.units ')
    fallback = withPart(fallback, 'leds', 'status')
    expect(fallback).toEqual({
      generator: 'thing',
      params: { units: 24 },
      params_from: { units: 'attributes.units' },
      parts: { leds: 'status' },
    })
    fallback = withParam(
      withSource(withPart(fallback, 'leds', ''), 'units', ''),
      'units',
      undefined,
    )
    expect(fallback).toEqual(withGenerator('thing'))
  })

  it('draw a generator’s part as the widget’s of that name, or its body', () => {
    expect(defaultPart('door', ['body', 'door'])).toBe('door')
    expect(defaultPart('leds', ['body', 'door'])).toBe('body')
    expect(defaultPart('leds', ['signal'])).toBeNull()
  })
})
