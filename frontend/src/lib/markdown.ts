/**
 * The agent's Markdown, as HTML safe to show (ADR-0071): paragraphs, emphasis, lists,
 * code, quotes and small tables. No links, images or raw HTML, whatever the text holds:
 * a drawing's texts reach the agent, and through it the page.
 */

import DOMPurify from 'dompurify'
import { Marked } from 'marked'

const ALLOWED_TAGS = [
  'p', 'br', 'strong', 'em', 'del', 'code', 'pre', 'ul', 'ol', 'li', 'blockquote',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
] // prettier-ignore

const markdown = new Marked({ gfm: true, breaks: true, async: false })

export function renderMarkdown(text: string): string {
  const html = markdown.parse(text, { async: false })
  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS,
    ALLOWED_ATTR: ['align'],
    KEEP_CONTENT: true, // a link's or an image's text stays, as text
  })
}
