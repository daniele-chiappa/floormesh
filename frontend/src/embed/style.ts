import type { EmbedMessages } from '@/locales/embed/en'

/**
 * The components' look, inside their shadow roots. The page restyles them through
 * CSS custom properties (docs/embedding.md), which cross into shadow roots.
 */
export const BASE_STYLE = `
:host {
  display: block;
  font: var(--floormesh-font, 14px/1.4 system-ui, sans-serif);
  color: var(--floormesh-color, #1f2328);
}
:host([hidden]) {
  display: none;
}
.body {
  box-sizing: border-box;
  height: 100%;
  overflow: auto;
  padding: 8px 12px;
  background: var(--floormesh-background, #ffffff);
  border: 1px solid var(--floormesh-border, #d0d7de);
  border-radius: var(--floormesh-radius, 6px);
}
.note {
  color: var(--floormesh-muted, #656d76);
}
`

/** A short message instead of the content, when the connection ended for a reason. */
export function ended(texts: EmbedMessages, error: string | null): string {
  const reasons = texts.ended as Partial<Record<string, string>>
  return (error && reasons[error]) || texts.disconnected
}
