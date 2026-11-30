import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'
import { configProblems, problemText, whereText } from '@/lib/config-problems'

afterEach(() => setLocale('en', false))

describe("a connector definition's problems", () => {
  const short = {
    path: ['config', 'subscriptions'],
    type: 'too_short',
    params: { field_type: 'Tuple', min_length: 1, actual_length: 0 },
    message: 'Tuple should have at least 1 item after validation, not 0',
  }

  it('are written in the language from their kind and values', () => {
    expect(problemText(short)).toBe('Add at least 1.')
    setLocale('it', false)
    expect(problemText(short)).toBe('Aggiungine almeno 1.')
    expect(
      problemText({ path: ['id'], type: 'string_pattern_mismatch', params: {}, message: '' }),
    ).toMatch(/^Solo lettere, cifre/)
  })

  it('say a text of one character at least left empty is required', () => {
    const empty = { path: ['id'], type: 'string_too_short', params: { min_length: 1 }, message: '' }
    expect(problemText(empty)).toBe('Required: fill it in.')
  })

  it('keep their English when their kind is not known here', () => {
    setLocale('it', false)
    expect(
      problemText({ path: ['config'], type: 'value_error', params: {}, message: 'give one of' }),
    ).toBe('give one of')
  })

  it('say where they are in words, an item by its place', () => {
    expect(whereText(['config', 'subscriptions', 0, 'topic'])).toMatch(/ › 1 › /)
    expect(whereText(['id'])).toBe('Id')
    expect(whereText(['config'])).toBe('Configuration')
  })

  it('are found at their path, and under a section', () => {
    const found = configProblems([short])
    expect(found.at('config.subscriptions')).toEqual(['Add at least 1.'])
    expect(found.under('config')).toBe(true)
    expect(found.under('config.broker')).toBe(false)
  })
})
