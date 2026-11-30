/**
 * Who made a change of a map's draft, as the editor and the map's page say it: the editor's
 * agent acts as the person who talks with it (ADR-0071). Apart from the editor's session, so
 * that the map's page does not load the editor.
 */
import type { WsDraft } from '@floormesh/contracts'

import { i18n } from '@/i18n'

export function changedBy(change: Pick<WsDraft, 'by' | 'via'>): string {
  const { t } = i18n.global
  const who = change.by ?? t('changedBy.someone')
  if (change.via === 'agent') return t('changedBy.viaAgent', { who })
  return change.via === 'mcp' ? t('changedBy.viaMcp', { who }) : who
}
