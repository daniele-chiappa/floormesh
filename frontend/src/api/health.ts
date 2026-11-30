import type { HealthResponse } from '@floormesh/contracts'

import { i18n } from '@/i18n'

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const response = await fetch('/health', { signal })
  if (!response.ok) {
    throw new Error(i18n.global.t('health.failed', { status: String(response.status) }))
  }
  return (await response.json()) as HealthResponse
}
