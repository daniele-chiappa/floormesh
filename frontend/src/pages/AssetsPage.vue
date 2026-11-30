<script setup lang="ts">
/**
 * Asset Administration Shells (ADR-0049): every shell the instance keeps, where it came
 * from and the entities it is for (those whose `asset_id` is its asset's global id). A
 * machine maker's AASX package is imported here; a shell read by an `aas` connector
 * comes and goes with its repository. Instance administrators only.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { deleteShell, importPackage, listShells } from '@/api/aas'
import { ApiError } from '@/api/http'
import type { ShellSummary } from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import { useSession } from '@/stores/session'
import { formatDate, formatNumber } from '@/lib/format'

const { t } = useI18n()
const session = useSession()
const shells = ref<ShellSummary[]>([])
const error = ref<string | null>(null)
const notice = ref<string | null>(null)
const busy = ref(false)
const isAdmin = computed(() => session.user?.is_admin ?? false)
/** The attribute that ties an entity to its asset, named in the intro as entities write it. */
const ASSET_ID = 'asset_id'

function message(failure: unknown): string {
  return failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
}

async function refresh(): Promise<void> {
  shells.value = await listShells()
}

/** Where a shell came from: imported here, or read by a connector (`connector:<name>`). */
function source(shell: ShellSummary): string {
  if (shell.source === 'upload') return t('assetsPage.imported')
  const connector = /^connector:(.*)$/.exec(shell.source)
  return connector ? t('assetsPage.connector', { name: connector[1] }) : shell.source
}

async function upload(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  busy.value = true
  error.value = null
  notice.value = null
  try {
    const imported = await importPackage(file)
    const names = imported.map((s) => s.id_short ?? s.id).join(', ')
    notice.value = t('assetsPage.importedShells', { file: file.name, names }, imported.length)
    await refresh()
  } catch (failure) {
    error.value = `${file.name}: ${message(failure)}`
  } finally {
    busy.value = false
    input.value = ''
  }
}

async function remove(shell: ShellSummary): Promise<void> {
  const what = shell.id_short ?? shell.id
  const question = shell.source.startsWith('connector:')
    ? t('assetsPage.confirmDeleteRead', { what })
    : t('assetsPage.confirmDelete', { what })
  if (!window.confirm(question)) return
  error.value = null
  try {
    await deleteShell(shell.id)
    await refresh()
  } catch (failure) {
    error.value = message(failure)
  }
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
  <main class="page assets">
    <div class="section-head">
      <h1>{{ t('assetsPage.title') }}</h1>
      <HelpLink guide="aas" section="aasx-packages" :topic="t('assetsPage.title')" />
    </div>
    <p v-if="!isAdmin" class="card muted">{{ t('assetsPage.adminsOnly') }}</p>
    <template v-else>
      <i18n-t keypath="assetsPage.intro" tag="p" class="muted intro" scope="global">
        <template #assetId>
          <code>{{ ASSET_ID }}</code>
        </template>
      </i18n-t>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="notice" class="card" role="status">{{ notice }}</p>
      <section class="card">
        <label class="import">
          {{ t('assetsPage.import') }}
          <input
            type="file"
            name="aasx-file"
            accept=".aasx,application/asset-administration-shell-package+xml"
            :disabled="busy"
            @change="upload"
          />
        </label>
      </section>
      <section class="card">
        <table class="list-table">
          <thead>
            <tr>
              <th>{{ t('assetsPage.columns.shell') }}</th>
              <th>{{ t('assetsPage.columns.asset') }}</th>
              <th>{{ t('assetsPage.columns.entities') }}</th>
              <th>{{ t('assetsPage.columns.submodels') }}</th>
              <th>{{ t('assetsPage.columns.from') }}</th>
              <th>
                <span class="visually-hidden">{{ t('assetsPage.columns.actions') }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in shells" :key="s.id" :data-shell="s.id">
              <td :data-label="t('assetsPage.columns.shell')">
                {{ s.id_short ?? '—' }}
                <span class="muted id" :title="s.id">{{ s.id }}</span>
              </td>
              <td :data-label="t('assetsPage.columns.asset')">
                <span class="id" :title="s.global_asset_id ?? ''">{{
                  s.global_asset_id ?? '—'
                }}</span>
              </td>
              <td :data-label="t('assetsPage.columns.entities')">
                <template v-if="s.entities.length">{{ s.entities.join(', ') }}</template>
                <span v-else class="muted">{{ t('assetsPage.noEntities') }}</span>
              </td>
              <td :data-label="t('assetsPage.columns.submodels')">
                {{ s.submodels.map((m) => m.id_short ?? m.id).join(', ') || '—' }}
                <span v-if="s.files.length" class="muted">
                  ·
                  {{
                    t('assetsPage.files', { n: formatNumber(s.files.length) }, s.files.length)
                  }}</span
                >
              </td>
              <td :data-label="t('assetsPage.columns.from')">
                {{ source(s) }}
                <span class="muted">· {{ formatDate(s.updated_at) }}</span>
              </td>
              <td>
                <button type="button" class="danger" @click="remove(s)">
                  {{ t('assetsPage.delete') }}
                </button>
              </td>
            </tr>
            <tr v-if="!shells.length">
              <td colspan="6" class="muted">{{ t('assetsPage.none') }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </main>
</template>

<style scoped>
/* Ids of shells, assets and submodels break rather than widen the page. */
.assets {
  overflow-wrap: anywhere;
}

.intro {
  max-width: 70ch;
}

.import {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: center;
}

/* Targets of 24 px at least (WCAG 2.5.8). */
button,
input[type='file'] {
  min-height: 24px;
}

input[type='file'] {
  max-width: 100%;
}

.id {
  display: block;
  max-width: 28ch;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.error {
  color: var(--fm-error);
}

/* On a narrow screen nothing scrolls sideways (WCAG 1.4.10): a shell's cells one under the
   other, each named. */
@media (max-width: 48rem) {
  .list-table thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .list-table tr,
  .list-table td {
    display: block;
  }

  .list-table tr {
    padding: 0.4rem 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .list-table td {
    padding: 0.1rem 0;
    border: 0;
  }

  .list-table td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
    font-size: 0.8rem;
  }

  .id {
    max-width: 100%;
  }
}
</style>
