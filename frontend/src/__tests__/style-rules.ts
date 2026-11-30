/**
 * The rules of a component's `<style>`, for tests of what its styles promise (a target's
 * size, a narrow screen's layout): jsdom lays nothing out, so the tests read the rules.
 */
export interface StyleRule {
  /** The media query the rule is in, as written (`(max-width: 480px)`), or ''. */
  media: string
  selectors: string[]
  declarations: Record<string, string>
}

export function styleRules(source: string): StyleRule[] {
  const css = [...source.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)]
    .map((m) => m[1])
    .join('\n')
    .replace(/\/\*[\s\S]*?\*\//g, '')
  const rules: StyleRule[] = []
  const open: string[] = []
  let text = ''
  for (const char of css) {
    if (char === '{') {
      open.push(text.trim())
      text = ''
    } else if (char === '}') {
      const prelude = open.pop() ?? ''
      if (!prelude.startsWith('@')) {
        const media = open.find((p) => p.startsWith('@media'))
        rules.push({
          media: media ? media.slice('@media'.length).trim() : '',
          selectors: prelude.split(',').map((s) => s.trim().replace(/\s+/g, ' ')),
          declarations: Object.fromEntries(
            text
              .split(';')
              .map((d) => d.split(':').map((part) => part.trim()))
              .filter(([name, value]) => name && value)
              .map(([name, ...value]) => [name, value.join(':')]),
          ),
        })
      }
      text = ''
    } else {
      text += char
    }
  }
  return rules
}

/** The declarations a selector gets, in a media query or outside any, the later winning. */
export function declarationsOf(
  source: string,
  selector: string,
  media = '',
): Record<string, string> {
  return Object.assign(
    {},
    ...styleRules(source)
      .filter((rule) => rule.media === media && rule.selectors.includes(selector))
      .map((rule) => rule.declarations),
  ) as Record<string, string>
}
