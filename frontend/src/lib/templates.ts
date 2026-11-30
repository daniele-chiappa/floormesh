/**
 * Widget templates (tooltips, popups): Mustache over the entity as the view
 * shows it, then sanitized. Templates come from widget packages, values from
 * devices: Mustache escapes `{{values}}`, and DOMPurify removes scripts,
 * event handlers, styles and form controls from whatever remains.
 */

import DOMPurify from 'dompurify'
import Mustache from 'mustache'

import type { LiveEntity } from '@floormesh/contracts'

const SANITIZE = {
  USE_PROFILES: { html: true },
  FORBID_TAGS: [
    'style',
    'form',
    'input',
    'button',
    'textarea',
    'select',
    'iframe',
    'object',
    'embed',
  ],
  FORBID_ATTR: ['style'],
}

/**
 * What every template may call besides its entity's values: `{{#number}}{{metrics.rate}}{{/number}}`
 * writes a number as `language` does, two decimals at most (`19,97`); what is not a number
 * stays as it is. Values outside it are written as they come, so that a number in an
 * attribute (an SVG's, a style's) keeps its point.
 */
function helpers(language: string | undefined): Mustache.Context {
  return new Mustache.Context({
    number: () => (text: string, render: (text: string) => string) => {
      const shown = render(text).trim()
      const value = Number(shown)
      return shown !== '' && Number.isFinite(value)
        ? value.toLocaleString(language, { maximumFractionDigits: 2 })
        : shown
    },
  })
}

/**
 * A template over an entity, or over what a link's window shows (`linkContext`), its
 * numbers written as `language` does, the page's (`<html lang>`) by default. The
 * application gives its language (`currentLocale()`), so that a computed drawing it follows
 * a change of language; a web component gives its own. Nothing here reads the
 * application's texts, so that the components' script does not carry them.
 */
export function renderTemplate(
  template: string,
  context: LiveEntity | object,
  language: string | undefined = pageLanguage(),
): string {
  return DOMPurify.sanitize(
    Mustache.render(template, new Mustache.Context(context, helpers(language))),
    SANITIZE,
  )
}

function pageLanguage(): string | undefined {
  return (typeof document !== 'undefined' && document.documentElement.lang) || undefined
}
