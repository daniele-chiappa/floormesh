/**
 * Dates, times and numbers as the interface's language writes them (ADR-0074): `13:05` and
 * `25.000` in Italian, `1:05 PM` and `25,000` in English. Read in a template or a computed,
 * they follow a change of language.
 */
import { currentLocale, i18n } from '@/i18n'

type When = string | number | Date

const at = (when: When): Date => (when instanceof Date ? when : new Date(when))

export function formatTime(when: When, options?: Intl.DateTimeFormatOptions): string {
  return at(when).toLocaleTimeString(currentLocale(), options)
}

export function formatDate(when: When, options?: Intl.DateTimeFormatOptions): string {
  return at(when).toLocaleDateString(currentLocale(), options)
}

export function formatDateTime(when: When, options?: Intl.DateTimeFormatOptions): string {
  return at(when).toLocaleString(currentLocale(), options)
}

export function formatNumber(value: number, options?: Intl.NumberFormatOptions): string {
  return value.toLocaleString(currentLocale(), options)
}

/**
 * A report's period as the person's language writes it, in the site's time zone. The
 * server's label is ISO (`2026-10-06`, `2026-W41`, `2026-10`, `2026-10-06 14:00`) or a day
 * and a shift's id (`2026-10-06 morning`); a grouping this client does not know keeps it.
 */
export function formatPeriod(
  period: { start: string; label: string },
  by: string,
  timeZone: string,
): string {
  const zone = { timeZone }
  try {
    switch (by) {
      case 'hour':
        return formatDateTime(period.start, {
          ...zone,
          day: 'numeric',
          month: 'short',
          hour: '2-digit',
          minute: '2-digit',
        })
      case 'shift': {
        const day = formatDate(period.start, { ...zone, day: 'numeric', month: 'short' })
        return `${day} ${period.label.split(' ').slice(1).join(' ')}`.trim()
      }
      case 'day':
        return formatDate(period.start, {
          ...zone,
          day: 'numeric',
          month: 'short',
          year: 'numeric',
        })
      case 'week': {
        const found = /^(\d{4})-W(\d{2})$/.exec(period.label)
        return found
          ? i18n.global.t('period.week', { week: String(Number(found[2])), year: found[1] })
          : period.label
      }
      case 'month':
        return formatDate(period.start, { ...zone, month: 'long', year: 'numeric' })
      default:
        return period.label
    }
  } catch {
    // A time zone this browser does not know.
    return period.label
  }
}

/**
 * The time a report covers, for `from {from} to {to}`: from its first period's start to its
 * last period's last day (or hour, grouped by hour), in the site's time zone, no later than
 * now. Days read well whatever the grouping: «dal 7 set 2026 al 20 set 2026», where weeks
 * would not.
 */
export function formatSpan(
  periods: readonly { start: string; end: string; label: string }[],
  by: string,
  timeZone: string,
): { from: string; to: string } {
  const first = periods[0]
  const last = periods[periods.length - 1]
  if (!first || !last) return { from: '', to: '' }
  const end = Math.min(Date.parse(last.end), Date.now())
  try {
    if (by === 'hour') {
      const options: Intl.DateTimeFormatOptions = {
        timeZone,
        day: 'numeric',
        month: 'short',
        hour: '2-digit',
        minute: '2-digit',
      }
      return {
        from: formatDateTime(first.start, options),
        to: formatDateTime(end, options),
      }
    }
    const options: Intl.DateTimeFormatOptions = {
      timeZone,
      day: 'numeric',
      month: 'short',
      year: 'numeric',
    }
    // A period's end is the next one's start: its last day is the one before.
    return { from: formatDate(first.start, options), to: formatDate(end - 1, options) }
  } catch {
    // A time zone this browser does not know.
    return { from: first.label, to: last.label }
  }
}
