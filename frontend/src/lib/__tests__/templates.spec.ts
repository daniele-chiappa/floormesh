import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'

import { entity } from '@floormesh/engine/fixtures'
import { renderTemplate } from '../templates'

describe('widget templates', () => {
  const agv = entity('agv-02', 1, 2, '2026-09-26T12:00:00Z', {
    attributes: { battery: 14.5, load: true, note: '<img src=x onerror=alert(1)>' },
  })

  it('render entity values with Mustache', () => {
    const html = renderTemplate(
      '<h3>{{id}}</h3><dd>{{attributes.battery}} %</dd>{{#attributes.load}}<b>loaded</b>{{/attributes.load}}',
      agv,
    )
    expect(html).toBe('<h3>agv-02</h3><dd>14.5 %</dd><b>loaded</b>')
  })

  it('escape values and sanitize what remains', () => {
    expect(renderTemplate('<p>{{attributes.note}}</p>', agv)).toBe(
      '<p>&lt;img src=x onerror=alert(1)&gt;</p>',
    )
    const unescaped = renderTemplate('<p>{{{attributes.note}}}</p>', agv)
    expect(unescaped).not.toContain('onerror')
    const hostile = renderTemplate(
      '<script>alert(1)</script><p style="color:red" onclick="x()">ok</p><form><input></form>',
      agv,
    )
    expect(hostile).toBe('<p>ok</p>')
  })

  it('write a number as the person reads it when the template asks', () => {
    const bench = { id: 'wb-a3', metrics: { rate: 19.9666, vs_shift: 0, pieces: 12345 } }
    const template =
      '{{#metrics.rate}}{{#number}}{{metrics.rate}}{{/number}} an hour{{/metrics.rate}}' +
      ' {{#number}}{{metrics.pieces}}{{/number}} {{#number}}{{id}}{{/number}}' +
      '{{#metrics.vs_shift}} never{{/metrics.vs_shift}} <b title="{{metrics.rate}}">'
    expect(renderTemplate(template, bench)).toBe(
      '19.97 an hour 12,345 wb-a3 <b title="19.9666"></b>',
    )
    setLocale('it', false)
    expect(renderTemplate(template, bench)).toBe(
      '19,97 an hour 12.345 wb-a3 <b title="19.9666"></b>',
    )
  })

  afterEach(() => setLocale('en', false))
})
