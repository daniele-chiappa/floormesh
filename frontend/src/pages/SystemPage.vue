<script setup lang="ts">
/**
 * The System page (DO2), for instance administrators: the version running and since
 * when, whether each part the backend needs works, what it holds now, what it can
 * carry on this machine (measured at start, ADR-0033), and the last warnings and errors
 * of its log with their request's id.
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import { fetchSystem } from '@/api/system'
import HelpLink from '@/components/HelpLink.vue'
import type { SystemInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'
import { formatDateTime, formatNumber } from '@/lib/format'

const REFRESH_MS = 5000
/** Whether a part works: a sign, its colour and its name say it. */
const SIGNS = { ok: '✓', failed: '✗' }

const { t, te } = useI18n()
const session = useSession()
const info = ref<SystemInfo | null>(null)
const error = ref<string | null>(null)
let timer: ReturnType<typeof setInterval> | undefined

const isAdmin = computed(() => session.user?.is_admin ?? false)

function uptime(seconds: number | null): string {
  if (seconds === null) return '—'
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  return [
    days && t('systemPage.uptime.days', { n: formatNumber(days) }),
    (days || hours) && t('systemPage.uptime.hours', { n: formatNumber(hours) }),
    t('systemPage.uptime.minutes', { n: formatNumber(minutes) }),
  ]
    .filter(Boolean)
    .join(' ')
}

/** An estimate to two significant figures: 1,086 is about 1,100. */
function about(value: number): string {
  if (value <= 0) return formatNumber(0)
  const step = 10 ** Math.max(0, Math.floor(Math.log10(value)) - 1)
  return formatNumber(Math.round(value / step) * step)
}

function percent(share: number): string {
  return formatNumber(share, { style: 'percent', maximumFractionDigits: 0 })
}

/** Connectors in a state, `3 connected`; the state's own name when it is not known here. */
function connectorsIn(state: string, counted: number | undefined): string {
  const count = counted ?? 0
  const key = `systemPage.connectorStates.${state}`
  return te(key) ? t(key, { n: formatNumber(count) }, count) : `${formatNumber(count)} ${state}`
}

/** What the server carries now, against its capacity (ADR-0033). */
const loadText = computed(() => {
  const load = info.value?.load
  if (!load) return ''
  const room =
    load.more_messages_per_second !== null && load.state !== 'over'
      ? load.more_sessions !== null
        ? t('systemPage.load.roomOrWindows', {
            messages: about(load.more_messages_per_second),
            windows: about(load.more_sessions),
          })
        : t('systemPage.load.room', { messages: about(load.more_messages_per_second) })
      : null
  const parts = [
    load.load !== null ? t('systemPage.load.share', { share: percent(load.load) }) : null,
    t('systemPage.load.traffic', {
      messages: about(load.messages_per_second),
      receiving: t('systemPage.load.receiving', { n: formatNumber(load.sessions) }, load.sessions),
      updates: about(load.session_updates_per_second),
      cpu: percent(load.cpu),
    }),
    t('systemPage.load.lag', { ms: formatNumber(load.loop_lag_p95_ms) }),
    room,
    load.state === 'over'
      ? t('systemPage.load.over')
      : load.state === 'near'
        ? t('systemPage.load.near')
        : null,
  ]
  return parts.filter(Boolean).join(' ')
})

function when(iso: string): string {
  return formatDateTime(iso)
}

async function refresh(): Promise<void> {
  try {
    info.value = await fetchSystem()
    error.value = null
  } catch (failure) {
    error.value = failure instanceof ApiError ? failure.message : String(failure)
  }
}

onMounted(async () => {
  if (!isAdmin.value) return
  await refresh()
  timer = setInterval(() => void refresh(), REFRESH_MS)
})
onUnmounted(() => clearInterval(timer))
</script>

<template>
  <main class="page system">
    <div class="section-head">
      <h1>{{ t('systemPage.title') }}</h1>
      <HelpLink guide="operations" section="the-system-page" :topic="t('systemPage.title')" />
    </div>
    <p v-if="!isAdmin" class="card muted">{{ t('systemPage.adminsOnly') }}</p>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <template v-if="info">
      <section class="card summary">
        <div>
          <i18n-t keypath="systemPage.version" tag="span" class="muted" scope="global">
            <template #version>
              <strong data-version>{{ info.version }}</strong>
            </template>
          </i18n-t>
          <span class="muted">
            · {{ info.env }} · {{ t('systemPage.python', { version: info.python }) }}</span
          >
        </div>
        <div>
          <span class="muted">{{ t('systemPage.upFor') }}</span> {{ uptime(info.uptime_seconds) }}
          <span v-if="info.started_at" class="muted">
            · {{ t('systemPage.since', { time: when(info.started_at) }) }}</span
          >
        </div>
        <div>
          <span class="muted">{{ t('systemPage.entities') }}</span>
          {{ formatNumber(info.entities) }} ·
          <span class="muted">{{ t('systemPage.liveViews') }}</span>
          {{ formatNumber(info.live_sessions) }} ·
          <span class="muted">{{ t('systemPage.connectors') }}</span>
          <span v-for="(count, state) in info.connectors" :key="state" class="state" :class="state">
            {{ connectorsIn(String(state), count) }}</span
          >
        </div>
      </section>

      <section class="card">
        <h2>{{ t('systemPage.parts') }}</h2>
        <ul class="checks">
          <li v-for="check of info.checks" :key="check.name" :class="check.ok ? 'ok' : 'error'">
            {{ check.ok ? SIGNS.ok : SIGNS.failed }} {{ check.name }}
            <span v-if="check.detail" class="muted">· {{ check.detail }}</span>
          </li>
        </ul>
      </section>

      <section class="card" data-capacity>
        <h2>{{ t('systemPage.capacity.title') }}</h2>
        <p v-if="!info.capacity" class="muted">{{ t('systemPage.capacity.notMeasured') }}</p>
        <template v-else>
          <i18n-t keypath="systemPage.capacity.ingests" tag="p" scope="global">
            <template #messages>
              <strong>{{ about(info.capacity.messages_per_second) }}</strong>
            </template>
            <template #target>{{ percent(info.capacity.target) }}</template>
          </i18n-t>
          <p class="muted">
            {{
              t('systemPage.capacity.costs', {
                ingest: formatNumber(info.capacity.ingest_us),
                look: formatNumber(info.capacity.look_us),
                update: formatNumber(info.capacity.update_us),
                send: formatNumber(info.capacity.send_us),
              })
            }}
            {{
              t(
                info.capacity.cpu_available < 0.9
                  ? 'systemPage.capacity.gotShared'
                  : 'systemPage.capacity.got',
                { cpu: percent(info.capacity.cpu_available) },
              )
            }}
            {{
              t('systemPage.capacity.measuredAt', {
                time: when(info.capacity.measured_at),
                seconds: formatNumber(info.capacity.seconds),
              })
            }}
          </p>
        </template>
        <p data-load :class="['load', info.load.state]">
          <strong>{{ t('systemPage.now') }}</strong> {{ loadText }}
        </p>
      </section>

      <section class="card">
        <h2>{{ t('systemPage.recent.title') }}</h2>
        <table class="list-table recent">
          <thead>
            <tr>
              <th>{{ t('systemPage.recent.when') }}</th>
              <th>{{ t('systemPage.recent.what') }}</th>
              <th>{{ t('systemPage.recent.details') }}</th>
              <th>{{ t('systemPage.recent.request') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(entry, index) of info.recent" :key="index" :class="entry.level">
              <td class="nowrap" :data-label="t('systemPage.recent.when')">{{ when(entry.at) }}</td>
              <td :data-label="t('systemPage.recent.what')">
                {{ entry.event }}
                <span v-if="entry.logger" class="muted"> · {{ entry.logger }}</span>
              </td>
              <td class="details" :data-label="t('systemPage.recent.details')">
                {{ entry.details }}
              </td>
              <td class="muted" :data-label="t('systemPage.recent.request')">
                {{ entry.request_id }}
              </td>
            </tr>
            <tr v-if="!info.recent.length">
              <td colspan="4" class="muted">{{ t('systemPage.recent.nothing') }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </main>
</template>

<style scoped>
/* Ids, loggers and details break rather than widen the page. */
.system {
  overflow-wrap: anywhere;
}

.summary {
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}

/* The version, in its muted label's sentence, in the text's colour. */
.summary strong {
  color: var(--fm-fg);
}

.checks {
  margin: 0;
  padding: 0;
  list-style: none;
}

.state {
  margin-left: 0.4rem;
}

.load.near {
  color: var(--fm-warning);
}

.load.over {
  color: var(--fm-error);
}

.state.connected {
  color: var(--fm-ok);
}

.state.error,
.state.stale {
  color: var(--fm-error);
}

tr.error td:first-child {
  border-left: 3px solid var(--fm-error);
}

tr.warning td:first-child {
  border-left: 3px solid #b7791f;
}

.details {
  font-size: 0.8rem;
  overflow-wrap: anywhere;
}

.nowrap {
  white-space: nowrap;
}

/* At 320 px the warnings and errors stack: one a block, each cell named (WCAG 1.4.10). */
@media (max-width: 40rem) {
  .recent thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .recent,
  .recent tbody,
  .recent tr,
  .recent td {
    display: block;
  }

  .recent tr {
    padding: 0.4rem 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .recent td {
    padding: 0.1rem 0;
    border: 0;
  }

  .recent td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
    font-size: 0.8rem;
  }

  /* The level's mark on the row's edge, as its first cell has it on a wide screen. */
  tr.error {
    border-left: 3px solid var(--fm-error);
    padding-left: 0.4rem;
  }

  tr.warning {
    border-left: 3px solid #b7791f;
    padding-left: 0.4rem;
  }

  tr.error td:first-child,
  tr.warning td:first-child {
    border-left: 0;
  }
}
</style>
