<script setup lang="ts">
/**
 * API tokens for machines (ADR 0031): integration clients, and displays that should
 * see more than a share link shows. Each token acts as a service account of its own
 * with the access given here, the way a team gives it: a level on every map and view
 * or on selected ones, and permissions. Instance administrators only.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import { listMaps } from '@/api/maps'
import { createToken, listTokens, revokeToken } from '@/api/tokens'
import { listViews } from '@/api/views'
import HelpLink from '@/components/HelpLink.vue'
import { TOKEN_PERMISSIONS as PERMISSIONS } from '@/lib/permissions'
import type {
  ApiTokenCreated,
  ApiTokenInfo,
  MapInfo,
  Permission,
  ResourceRef,
  ViewInfo,
} from '@floormesh/contracts'
import { useSession } from '@/stores/session'
import { formatDate } from '@/lib/format'

/** How long a new token lasts, named by `tokensPage.expiries`. */
const EXPIRIES = [
  { key: 'days30', days: 30 },
  { key: 'days90', days: 90 },
  { key: 'year', days: 365 },
  { key: 'never', days: null },
] as const
/** How a request carries a token: HTTP's words. */
const BEARER = 'Authorization: Bearer …'

const { t } = useI18n()
const session = useSession()
const tokens = ref<ApiTokenInfo[]>([])
const views = ref<ViewInfo[]>([])
const maps = ref<MapInfo[]>([])
const error = ref<string | null>(null)
const busy = ref(false)
const created = ref<ApiTokenCreated | null>(null)
const copied = ref(false)

const name = ref('')
const access = ref<'read' | 'write'>('read')
const everything = ref(false)
const selected = ref<string[]>([]) // `view:<id>` / `map:<id>`
const permissions = ref<Permission[]>([])
const expiry = ref(1)

const isAdmin = computed(() => session.user?.is_admin ?? false)
const titles = computed(() => {
  const found = new Map<string, string>()
  for (const v of views.value) found.set(`view:${v.id}`, v.title)
  for (const m of maps.value) found.set(`map:${m.id}`, m.title)
  return found
})

function message(failure: unknown): string {
  return failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
}

async function refresh(): Promise<void> {
  const [listed, allViews, allMaps] = await Promise.all([listTokens(), listViews(), listMaps()])
  tokens.value = listed
  views.value = allViews
  maps.value = allMaps
}

function scope(token: ApiTokenInfo): string {
  const access = t(`tokensPage.access.${token.access}`)
  if (token.includes_all) return t('tokensPage.scope.everything', { access })
  const names = token.resources.map(
    (r) =>
      titles.value.get(`${r.type}:${r.id}`) ??
      t('tokensPage.scope.deleted', { type: t(`tokensPage.types.${r.type}`) }),
  )
  return names.length
    ? t('tokensPage.scope.on', { access, names: names.join(', ') })
    : t('tokensPage.scope.nothing')
}

function status(token: ApiTokenInfo): string {
  if (token.revoked_at) return t('tokensPage.status.revoked', { date: day(token.revoked_at) })
  if (token.expires_at && new Date(token.expires_at) <= new Date()) {
    return t('tokensPage.status.expired')
  }
  return token.expires_at
    ? t('tokensPage.status.until', { date: day(token.expires_at) })
    : t('tokensPage.status.untilRevoked')
}

function day(iso: string | null): string {
  return iso ? formatDate(iso) : '—'
}

async function create(): Promise<void> {
  busy.value = true
  error.value = null
  copied.value = false
  try {
    const days = EXPIRIES[expiry.value]?.days ?? null
    const resources: ResourceRef[] = everything.value
      ? []
      : selected.value.map((key) => {
          const [type, id] = key.split(':') as ['view' | 'map', string]
          return { type, id }
        })
    created.value = await createToken({
      name: name.value,
      access: access.value,
      includes_all: everything.value,
      resources,
      permissions: permissions.value,
      expires_at: days === null ? null : new Date(Date.now() + days * 86_400_000).toISOString(),
    })
    name.value = ''
    selected.value = []
    permissions.value = []
    await refresh()
  } catch (failure) {
    error.value = message(failure)
  } finally {
    busy.value = false
  }
}

async function revoke(token: ApiTokenInfo): Promise<void> {
  if (!window.confirm(t('tokensPage.revokeConfirm', { name: token.name }))) return
  error.value = null
  try {
    await revokeToken(token.id)
    await refresh()
  } catch (failure) {
    error.value = message(failure)
  }
}

async function copy(): Promise<void> {
  if (!created.value) return
  await navigator.clipboard.writeText(created.value.secret)
  copied.value = true
}

onMounted(async () => {
  if (!isAdmin.value) return
  try {
    await refresh()
  } catch (failure) {
    error.value = message(failure)
  }
})
</script>

<template>
  <main class="page tokens">
    <div class="section-head">
      <h1>{{ t('tokensPage.title') }}</h1>
      <HelpLink guide="api-tokens" :topic="t('tokensPage.title')" />
    </div>
    <p v-if="!isAdmin" class="card muted">{{ t('tokensPage.adminsOnly') }}</p>
    <template v-else>
      <i18n-t keypath="tokensPage.intro" tag="p" class="muted intro" scope="global">
        <template #header
          ><code>{{ BEARER }}</code></template
        >
      </i18n-t>
      <p v-if="error" class="error" role="alert">{{ error }}</p>

      <section v-if="created" class="card secret" role="status">
        <h2>{{ t('tokensPage.copyNow', { name: created.token.name }) }}</h2>
        <p class="muted">{{ t('tokensPage.shownOnce') }}</p>
        <div class="actions">
          <code data-secret>{{ created.secret }}</code>
          <button type="button" @click="copy">
            {{ copied ? t('tokensPage.copied') : t('tokensPage.copy') }}
          </button>
          <button type="button" @click="created = null">{{ t('tokensPage.done') }}</button>
        </div>
      </section>

      <section class="card">
        <table class="list-table token-list">
          <thead>
            <tr>
              <th>{{ t('tokensPage.columns.token') }}</th>
              <th>{{ t('tokensPage.columns.may') }}</th>
              <th>{{ t('tokensPage.columns.made') }}</th>
              <th>{{ t('tokensPage.columns.lastUsed') }}</th>
              <th>{{ t('tokensPage.columns.valid') }}</th>
              <th>
                <span class="visually-hidden">{{ t('tokensPage.columns.actions') }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="token in tokens" :key="token.id" :class="{ revoked: token.revoked_at }">
              <td :data-label="t('tokensPage.columns.token')">
                {{ token.name }} <span class="muted">· {{ token.prefix }}…</span>
              </td>
              <td :data-label="t('tokensPage.columns.may')">
                {{ scope(token) }}
                <span v-if="token.permissions.length" class="muted">
                  · {{ token.permissions.join(', ') }}</span
                >
              </td>
              <td :data-label="t('tokensPage.columns.made')">
                {{ day(token.created_at) }}
                <span v-if="token.created_by" class="muted">· {{ token.created_by.username }}</span>
              </td>
              <td :data-label="t('tokensPage.columns.lastUsed')">{{ day(token.last_used_at) }}</td>
              <td :data-label="t('tokensPage.columns.valid')">{{ status(token) }}</td>
              <td>
                <button
                  v-if="!token.revoked_at"
                  type="button"
                  class="danger"
                  @click="revoke(token)"
                >
                  {{ t('tokensPage.revoke') }}
                </button>
              </td>
            </tr>
            <tr v-if="!tokens.length">
              <td colspan="6" class="muted">{{ t('tokensPage.none') }}</td>
            </tr>
          </tbody>
        </table>
      </section>

      <section class="card">
        <h2>{{ t('tokensPage.new') }}</h2>
        <form @submit.prevent="create">
          <div class="fields">
            <label
              >{{ t('tokensPage.name') }}
              <input
                v-model="name"
                name="token-name"
                required
                maxlength="100"
                :placeholder="t('tokensPage.namePlaceholder')"
            /></label>
            <label>
              {{ t('tokensPage.accessLabel') }}
              <select v-model="access" name="token-access">
                <option value="read">{{ t('tokensPage.access.read') }}</option>
                <option value="write">{{ t('tokensPage.access.write') }}</option>
              </select>
            </label>
            <label>
              {{ t('tokensPage.validFor') }}
              <select v-model.number="expiry" name="token-expiry">
                <option v-for="(e, i) of EXPIRIES" :key="e.key" :value="i">
                  {{ t(`tokensPage.expiries.${e.key}`) }}
                </option>
              </select>
            </label>
          </div>
          <fieldset>
            <legend>{{ t('tokensPage.on') }}</legend>
            <label
              ><input v-model="everything" type="checkbox" name="token-all" />
              {{ t('tokensPage.everything') }}</label
            >
            <template v-if="!everything">
              <label v-for="v of views" :key="v.id"
                ><input v-model="selected" type="checkbox" :value="`view:${v.id}`" />
                {{ t('tokensPage.view', { title: v.title }) }}
                <span class="muted">· {{ v.slug }}</span></label
              >
              <label v-for="m of maps" :key="m.id"
                ><input v-model="selected" type="checkbox" :value="`map:${m.id}`" />
                {{ t('tokensPage.map', { title: m.title }) }}
                <span class="muted">· {{ m.slug }}</span></label
              >
            </template>
          </fieldset>
          <fieldset>
            <legend>{{ t('tokensPage.permissions') }}</legend>
            <label v-for="(what, p) of PERMISSIONS" :key="p"
              ><input v-model="permissions" type="checkbox" :value="p" /> <code>{{ p }}</code>
              <span class="muted"> · {{ what }}</span></label
            >
          </fieldset>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">
              {{ t('tokensPage.create') }}
            </button>
          </div>
        </form>
      </section>
    </template>
  </main>
</template>

<style scoped>
/* Names, slugs and prefixes break rather than widen the page. */
.tokens {
  overflow-wrap: anywhere;
}

/* Targets of 24 px at least (WCAG 2.5.8): buttons, and the labels a checkbox is in. */
button,
fieldset label {
  min-height: 24px;
}

.intro {
  margin: 0 0 1rem;
}

fieldset {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0.75rem 0 0;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 0.9rem;
}

.secret code {
  padding: 0.35rem 0.5rem;
  border-radius: 5px;
  background: var(--fm-bg);
  word-break: break-all;
}

tr.revoked td {
  color: var(--fm-muted);
}

/* At 320 px the tokens stack: one token a block, each cell named (WCAG 1.4.10). */
@media (max-width: 40rem) {
  .token-list thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .token-list,
  .token-list tbody,
  .token-list tr,
  .token-list td {
    display: block;
  }

  .token-list tr {
    padding: 0.4rem 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .token-list td {
    padding: 0.1rem 0;
    border: 0;
  }

  .token-list td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
    font-size: 0.8rem;
  }
}
</style>
