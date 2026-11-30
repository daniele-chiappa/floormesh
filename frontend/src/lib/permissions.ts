import type { Permission } from '@floormesh/contracts'

import { i18n } from '@/i18n'

/** Every permission: the type makes sure none is missing. */
const ALL: Record<Permission, true> = {
  'maps:create': true,
  'views:create': true,
  'persons:full': true,
  'entities:move': true,
  'entities:operate': true,
  'links:edit': true,
  'widgets:manage': true,
  'alarms:ack': true,
  'alarms:shelve': true,
  'alarms:manage': true,
  'evacuation:call': true,
  'connectors:manage': true,
  'integrations:manage': true,
  'locations:write': true,
  'people:manage': true,
  'assignments:edit': true,
  'connectors:push': true,
}

/**
 * What some permissions let one do, in the person's language (locale area `permissions`):
 * each read when it is shown, so a change of language shows at once.
 */
function described<P extends Permission>(names: readonly P[]): Record<P, string> {
  const out = {} as Record<P, string>
  for (const name of names) {
    Object.defineProperty(out, name, {
      enumerable: true,
      get: () => i18n.global.t(`permissions.${name}`),
    })
  }
  return out
}

const NAMES = Object.keys(ALL) as Permission[]

/** What each permission lets one do. */
export const PERMISSIONS = described(NAMES)

/** A token's: all but creating maps and views, which is for people (ADR-0031). */
export type TokenPermission = Exclude<Permission, 'maps:create' | 'views:create'>
export const TOKEN_PERMISSIONS = described(
  NAMES.filter((p): p is TokenPermission => p !== 'maps:create' && p !== 'views:create'),
)
