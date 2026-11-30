<script setup lang="ts">
/** Share links of a public view: create (the URL is shown once), list, revoke. */
import { onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import { createShare, listShares, revokeShare } from '@/api/views'
import HelpLink from '@/components/HelpLink.vue'
import type { ShareLinkInfo } from '@floormesh/contracts'
import { formatDateTime } from '@/lib/format'

const props = defineProps<{ slug: string; public: boolean }>()
const { t } = useI18n()

const links = ref<ShareLinkInfo[]>([])
const label = ref('')
const expires = ref('')
const password = ref('')
const embed = ref(false)
const created = ref<string | null>(null)
const error = ref<string | null>(null)

async function load(): Promise<void> {
  if (props.public) links.value = await listShares(props.slug)
}

async function create(): Promise<void> {
  error.value = null
  try {
    const result = await createShare(props.slug, {
      ...(label.value ? { label: label.value } : {}),
      ...(expires.value ? { expires_at: new Date(expires.value).toISOString() } : {}),
      ...(password.value ? { password: password.value } : {}),
      embed: embed.value,
    })
    created.value = `${window.location.origin}${result.path}`
    label.value = expires.value = password.value = ''
    embed.value = false
    await load()
  } catch (failure) {
    error.value = failure instanceof ApiError ? failure.message : String(failure)
  }
}

async function revoke(link: ShareLinkInfo): Promise<void> {
  if (!window.confirm(t('shareLinks.revokeConfirm', { name: link.label ?? link.id }))) return
  await revokeShare(props.slug, link.id)
  await load()
}

async function copy(): Promise<void> {
  if (created.value) await navigator.clipboard?.writeText(created.value)
}

const when = (ts: string | null) => (ts ? formatDateTime(ts) : '—')

/** What a link has besides opening the view: the map alone, a password. */
const options = (link: ShareLinkInfo) =>
  [
    link.embed ? t('shareLinks.options.embed') : '',
    link.has_password ? t('shareLinks.options.password') : '',
  ]
    .filter(Boolean)
    .join(', ') || '—'

onMounted(load)
watch(() => props.public, load)
</script>

<template>
  <section class="card share-links">
    <div class="section-head">
      <h2>{{ t('shareLinks.title') }}</h2>
      <HelpLink guide="views" section="share-links" :topic="t('shareLinks.title')" />
    </div>
    <p v-if="!public" class="muted">{{ t('shareLinks.publicOnly') }}</p>
    <template v-else>
      <div v-if="created" class="created" role="status">
        <i18n-t keypath="shareLinks.created" tag="span" scope="global">
          <template #link
            ><strong>{{ t('shareLinks.newLink') }}</strong></template
          >
        </i18n-t>
        <code>{{ created }}</code>
        <button type="button" @click="copy">{{ t('shareLinks.copy') }}</button>
      </div>
      <form class="fields" @submit.prevent="create">
        <label
          >{{ t('shareLinks.label') }}
          <input v-model="label" name="label" :placeholder="t('shareLinks.labelPlaceholder')"
        /></label>
        <label
          >{{ t('shareLinks.expires') }}
          <input v-model="expires" name="expires" type="datetime-local"
        /></label>
        <label
          >{{ t('shareLinks.password') }}
          <input
            v-model="password"
            name="share-password"
            type="password"
            autocomplete="new-password"
        /></label>
        <label class="inline"
          ><span
            ><input v-model="embed" name="embed" type="checkbox" />
            {{ t('shareLinks.embed') }}</span
          ></label
        >
        <div class="actions">
          <button class="primary" type="submit">{{ t('shareLinks.create') }}</button>
        </div>
      </form>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <table v-if="links.length" class="list-table">
        <thead>
          <tr>
            <th>{{ t('shareLinks.label') }}</th>
            <th>{{ t('shareLinks.columns.status') }}</th>
            <th>{{ t('shareLinks.columns.options') }}</th>
            <th>{{ t('shareLinks.expires') }}</th>
            <th>{{ t('shareLinks.columns.lastAccess') }}</th>
            <th>{{ t('shareLinks.columns.visits') }}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="link in links" :key="link.id" :data-status="link.status">
            <td>{{ link.label ?? '—' }}</td>
            <td :class="{ ok: link.status === 'active', muted: link.status !== 'active' }">
              {{ t(`shareLinks.states.${link.status}`) }}
            </td>
            <td class="muted">{{ options(link) }}</td>
            <td>{{ when(link.expires_at) }}</td>
            <td>{{ when(link.last_access_at) }}</td>
            <td>{{ link.access_count }}</td>
            <td>
              <button
                v-if="link.status === 'active'"
                class="danger"
                type="button"
                @click="revoke(link)"
              >
                {{ t('shareLinks.revoke') }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="muted">{{ t('shareLinks.none') }}</p>
    </template>
  </section>
</template>

<style scoped>
.created {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  margin-bottom: 0.75rem;
  padding: 0.5rem 0.75rem;
  border-radius: 6px;
  background: color-mix(in srgb, var(--fm-ok) 12%, transparent);
}

code {
  word-break: break-all;
}

.inline {
  justify-content: flex-end;
}
</style>
