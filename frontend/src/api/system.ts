import type { SystemInfo } from '@floormesh/contracts'
import { http } from './http'

/** What runs, whether its parts work, the last warnings and errors; administrators only. */
export const fetchSystem = () => http.get<SystemInfo>('/api/system')
