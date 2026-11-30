import { describe, expect, it } from 'vitest'

import { fieldsOf, readField } from '../schema-form'

/** The wall generator's parameters, as Pydantic writes their schema. */
const WALL = {
  additionalProperties: false,
  properties: {
    height: { default: 3.0, exclusiveMinimum: 0, title: 'Height', type: 'number' },
    levels: { default: 1, exclusiveMinimum: 0, title: 'Levels', type: 'integer' },
    mode: {
      default: 'outline',
      description: '`outline`: closed shapes are centre lines.',
      enum: ['outline', 'solid'],
      title: 'Mode',
      type: 'string',
    },
    color: { default: '#3a4049', pattern: '^#[0-9A-Fa-f]{6}$', title: 'Color', type: 'string' },
    widget: {
      anyOf: [{ maxLength: 64, type: 'string' }, { type: 'null' }],
      default: null,
      title: 'Widget',
    },
    visible: { default: true, title: 'Visible', type: 'boolean' },
  },
  title: 'WallParams',
  type: 'object',
}

describe('forms from JSON Schema', () => {
  it('know numbers, choices, colours, optional text and booleans', () => {
    const fields = Object.fromEntries(fieldsOf(WALL).map((f) => [f.key, f]))

    expect(fields.height).toMatchObject({ type: 'number', fallback: 3, min: 0, label: 'Height' })
    expect(fields.levels!.type).toBe('integer')
    expect(fields.mode).toMatchObject({ type: 'choice', options: ['outline', 'solid'] })
    expect(fields.mode!.description).toMatch(/centre lines/)
    expect(fields.color!.type).toBe('color')
    expect(fields.widget).toMatchObject({ type: 'text', fallback: null })
    expect(fields.visible!.type).toBe('boolean')
  })

  it('read typed values, and nothing (the default) when empty', () => {
    const [height, levels] = fieldsOf(WALL)

    expect(readField(height!, '4.5')).toBe(4.5)
    expect(readField(levels!, '2.6')).toBe(3)
    expect(readField(height!, '')).toBeUndefined()
    expect(readField(height!, 'abc')).toBeUndefined()
  })
})
