/**
 * The printable reports' text on their page, at least 4.5:1 in the light theme and in the
 * dark one (WCAG 1.4.3): every `color` of their styles, worked out from the theme's colours
 * in `App.vue`, against the page's background.
 */
import { describe, expect, it } from 'vitest'

import app from '@/App.vue?raw'
import baseline from '../BaselineReportPage.vue?raw'
import oee from '../OeeReportPage.vue?raw'

type Rgb = [number, number, number]
type Theme = Record<string, Rgb>

const rgb = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb

function tokens(css: string): Theme {
  return Object.fromEntries(
    [...css.matchAll(/--fm-([\w-]+):\s*(#[0-9a-f]{6})\b/gi)].map((m) => [m[1]!, rgb(m[2]!)]),
  )
}

/** The light theme's colours, and the dark one's over them. */
function themes(): Record<'light' | 'dark', Theme> {
  const [light, dark] = app.split('@media (prefers-color-scheme: dark)')
  const base = tokens(light!)
  return { light: base, dark: { ...base, ...tokens(dark!.split(/\n}\n/)[0]!) } }
}

/** A colour of a style: a theme's colour, or two of them mixed in sRGB. */
function resolve(value: string, theme: Theme): Rgb {
  const one = (name: string) => {
    const colour = theme[name]
    if (!colour) throw new Error(`no --fm-${name} in the theme`)
    return colour
  }
  const mix = /^color-mix\(in srgb, var\(--fm-([\w-]+)\) (\d+)%, var\(--fm-([\w-]+)\)\)$/.exec(
    value,
  )
  if (mix) {
    const [a, b, share] = [one(mix[1]!), one(mix[3]!), Number(mix[2]) / 100]
    return a.map((c, i) => c * share + b[i]! * (1 - share)) as Rgb
  }
  const plain = /^var\(--fm-([\w-]+)\)$/.exec(value)
  if (plain) return one(plain[1]!)
  throw new Error(`a colour the test cannot read: ${value}`)
}

function luminance(colour: Rgb): number {
  const [r, g, b] = colour.map((c) => {
    const s = c / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!
}

function contrast(a: Rgb, b: Rgb): number {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (high! + 0.05) / (low! + 0.05)
}

/** The text colours a component's style gives, with their selectors. */
function textColours(source: string): { selector: string; value: string }[] {
  const style = /<style[^>]*>([\s\S]*?)<\/style>/.exec(source)?.[1] ?? ''
  const found: { selector: string; value: string }[] = []
  for (const rule of style.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
    for (const color of rule[2]!.matchAll(/(?:^|[\s;])color:\s*([^;]+);/g)) {
      found.push({ selector: rule[1]!.trim(), value: color[1]!.trim() })
    }
  }
  return found
}

describe('the reports’ text', () => {
  for (const [name, source] of [
    ['the OEE report', oee],
    ['the baseline report', baseline],
  ] as const) {
    it(`is at least 4.5:1 on ${name}'s page, light and dark (WCAG 1.4.3)`, () => {
      const colours = textColours(source)
      expect(colours.map((c) => c.selector)).toContain('.actions a') // its links
      const short: string[] = []
      for (const [scheme, theme] of Object.entries(themes())) {
        for (const { selector, value } of colours) {
          const ratio = contrast(resolve(value, theme), theme.bg!)
          if (ratio < 4.5) short.push(`${scheme} ${selector}: ${ratio.toFixed(2)}`)
        }
      }
      expect(short).toEqual([])
    })
  }

  it('would be short of it with the light theme’s accent alone, as links were', () => {
    const { light } = themes()
    expect(contrast(light.accent!, light.bg!)).toBeLessThan(4.5)
  })
})
