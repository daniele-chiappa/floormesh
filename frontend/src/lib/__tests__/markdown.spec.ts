import { describe, expect, it } from 'vitest'

import { renderMarkdown } from '../markdown'

describe("the agent's Markdown", () => {
  it('keeps emphasis, lists, code and tables', () => {
    const html = renderMarkdown('**42** walls:\n\n- `W1`\n- W2\n\n| a | b |\n|---|---|\n| 1 | 2 |')
    expect(html).toContain('<strong>42</strong>')
    expect(html).toContain('<li><code>W1</code></li>')
    expect(html).toContain('<td>1</td>')
  })

  it('shows no links, images or raw HTML, whatever the text says', () => {
    const html = renderMarkdown(
      'See [this](https://evil.example) ![x](https://evil.example/p.png) <script>alert(1)</script>' +
        '<img src=x onerror=alert(1)> <a href="javascript:alert(1)">go</a>',
    )
    expect(html).not.toMatch(/<a|<img|<script|onerror|javascript:/)
    expect(html).toContain('this')
  })
})
