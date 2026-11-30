<script setup lang="ts">
/**
 * `/v/:viewId`: a view for signed-in users. With `?embed=1`, the map alone, framed in a
 * host page that FloorMesh trusts, which hands it the person's token (ADR-0035).
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import { fetchViewAgentStatus } from '@/api/agent'
import { ApiError } from '@/api/http'
import { fetchView, fetchViewScene, updateView } from '@/api/views'
import HelpLink from '@/components/HelpLink.vue'
import LiveMap from '@/components/LiveMap.vue'
import type { AlarmOccurrence, ViewInfo, WsErrorCode } from '@floormesh/contracts'
import type { AgentStatus } from '@/lib/agent-types'
import { hostOrigin, onHost, signInThroughHost, tellHost } from '@/lib/embed'
import { useSession } from '@/stores/session'
import { usePageSubject } from '@/lib/page-title'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const slug = computed(() => String(route.params.viewId))
const info = ref<ViewInfo | null>(null)
usePageSubject(() => info.value?.title)
const error = ref<string | null>(null)
const map = ref<InstanceType<typeof LiveMap> | null>(null)
const layoutNote = ref<string | null>(null)
const canWrite = computed(() => info.value?.access === 'write' || info.value?.access === 'admin')
const session = useSession()
const embed = computed(() => route.query.embed === '1')
/** The trusted page this one is framed in, if any. */
const host = embed.value ? hostOrigin(session.config?.trusted_origins ?? []) : null
const waiting = ref(false)
/** The agent, when it is on in the view for the person signed in (ADR-0072). */
const agent = ref<AgentStatus | null>(null)

async function load(): Promise<void> {
  if (embed.value && !session.user) {
    // Nobody signed in yet: the host's token will sign the person in.
    waiting.value = host !== null
    if (!host) error.value = t('viewPage.notTrusted')
    return
  }
  try {
    info.value = await fetchView(slug.value)
    error.value = null
    void loadAgent()
  } catch (failure) {
    error.value =
      failure instanceof ApiError && failure.status === 404
        ? t('liveMap.ended.not_found')
        : t('viewPage.cannotOpen', {
            why: failure instanceof Error ? failure.message : String(failure),
          })
  }
}

/** Whether the person may ask the agent here: signed in, not in a frame, the view allowing it. */
async function loadAgent(): Promise<void> {
  const shown = info.value
  if (embed.value || !session.user || !shown?.spec.agent) {
    agent.value = null
    return
  }
  try {
    const status = await fetchViewAgentStatus(shown.slug)
    agent.value = status.enabled ? status : null
  } catch {
    agent.value = null // the view works without it
  }
}

/** The instant replayed goes in the URL (`?at=`), so that a link reopens it. */
function replayed(at: string | null): void {
  const query = { ...route.query }
  delete query.at
  void router.replace({ query: at ? { ...query, at } : query })
}

async function ended(code: WsErrorCode | null): Promise<void> {
  if (code !== 'unauthenticated' && code !== 'access_ended') return
  if (host) tellHost(host, { type: 'floormesh:auth-required' })
  else await router.push({ name: 'login', query: { next: route.fullPath } })
}

/** The windows open now become the view's default layout (ADR-0024), for everyone. */
async function saveLayout(): Promise<void> {
  const made = map.value?.layoutForView()
  if (!made || !info.value) return
  try {
    const fresh = await fetchView(info.value.slug)
    info.value = await updateView(
      fresh.slug,
      { ...fresh.spec, layout: made.layout },
      fresh.revision,
    )
    const n = made.layout.windows.length
    layoutNote.value = made.people
      ? t('viewPage.layout.savedWithoutPeople', { n, people: made.people }, n)
      : t('viewPage.layout.saved', { n }, n)
  } catch (failure) {
    layoutNote.value = t('viewPage.layout.notSaved', {
      why: failure instanceof Error ? failure.message : String(failure),
    })
  }
}

const stopHost = host
  ? signInThroughHost(host, async () => {
      const first = !session.user
      await session.reload()
      waiting.value = false
      if (first) await load()
    })
  : null
// The host's commands go to the map, and what happens on it goes back (ADR-0035).
const stopCommands = host
  ? onHost(
      host,
      (message) => {
        if (message.type === 'floormesh:token' || message.type === 'floormesh:session') return
        if (message.type === 'floormesh:search') {
          void answerSearch(host, message.query, message.show)
          return
        }
        const refused = map.value
          ? map.value.command(message)
          : { code: 'not_found' as const, message: 'The view is not open yet.' }
        void Promise.resolve(refused).then((r) => {
          if (r) tellHost(host, { type: 'floormesh:error', ...r })
        })
      },
      (type) =>
        tellHost(host, {
          type: 'floormesh:error',
          code: 'bad_message',
          message: `Not a valid ${type} message of version 1.`,
        }),
    )
  : null
onBeforeUnmount(() => {
  stopHost?.()
  stopCommands?.()
})

/** A host's search (ADR-0040): what the view finds goes back, and shows on the map. */
async function answerSearch(origin: string, query: string, show: boolean): Promise<void> {
  if (!map.value) {
    tellHost(origin, {
      type: 'floormesh:error',
      code: 'not_found',
      message: 'The view is not open yet.',
    })
    return
  }
  try {
    tellHost(origin, {
      type: 'floormesh:search-results',
      results: await map.value.searchFor(query, show),
    })
  } catch (failure) {
    const message = failure instanceof Error ? failure.message : String(failure)
    tellHost(origin, { type: 'floormesh:error', code: 'search_failed', message })
  }
}

function opened(): void {
  if (host && info.value) tellHost(host, { type: 'floormesh:ready', view: info.value.slug })
}

function picked(entity: string | null, link: string | null): void {
  if (host) tellHost(host, { type: 'floormesh:pick', entity, link })
}

function selected(entity: string | null): void {
  if (host) tellHost(host, { type: 'floormesh:selection', entity })
}

function raised(fresh: AlarmOccurrence[]): void {
  for (const alarm of fresh) if (host) tellHost(host, { type: 'floormesh:alarm', alarm })
}

watch(slug, load, { immediate: true })
</script>

<template>
  <main class="view-page" :class="{ embed }">
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-else-if="waiting" class="waiting" role="status">{{ t('viewPage.signingIn') }}</p>
    <template v-else-if="info">
      <div v-if="!embed" class="title">
        <h1>{{ info.title }}</h1>
        <HelpLink guide="views" section="in-the-web-client" :topic="t('titles.view')" />
        <span class="meta"
          >{{ t(`visibility.${info.visibility}`) }} · {{ t(`access.${info.access}`) }}</span
        >
        <span class="actions">
          <span v-if="layoutNote" class="layout-note" role="status">{{ layoutNote }}</span>
          <button
            v-if="agent"
            type="button"
            name="agent"
            :title="t('viewPage.agent.about')"
            @click="map?.openAgent()"
          >
            {{ t('viewPage.agent.name') }}
          </button>
          <button
            v-if="info.spec.layout"
            type="button"
            name="layout-reset"
            :title="t('viewPage.layout.resetAbout')"
            @click="map?.resetLayout()"
          >
            {{ t('viewPage.layout.reset') }}
          </button>
          <button
            v-if="canWrite"
            type="button"
            name="layout-save"
            :title="t('viewPage.layout.saveAbout')"
            @click="saveLayout"
          >
            {{ t('viewPage.layout.save') }}
          </button>
          <RouterLink
            v-if="canWrite"
            class="edit"
            :to="{ name: 'view-edit', params: { slug: info.slug } }"
            >{{
              info.access === 'admin' ? t('viewPage.editAndShare') : t('viewPage.edit')
            }}</RouterLink
          >
        </span>
      </div>
      <LiveMap
        ref="map"
        :key="info.slug"
        class="map"
        :target="{ view: info.slug }"
        :layers="info.spec.layers"
        :camera="info.spec.camera"
        :mode="info.spec.mode"
        :walls="info.spec.walls"
        :load-scene="(floor) => fetchViewScene(info!.slug, floor)"
        show-connectors
        replay
        :at="typeof route.query.at === 'string' ? route.query.at : null"
        :default-layout="info.spec.layout"
        :embed="embed"
        :can-write="canWrite"
        :kinds="info.spec.filters.kinds"
        :locations="info.spec.locations"
        :search="info.spec.search"
        :agent="agent"
        @view-changed="load"
        @ended="ended"
        @at="replayed"
        @opened="opened"
        @pick="picked"
        @selection="selected"
        @alarms="raised"
      />
    </template>
  </main>
</template>

<style scoped>
.view-page {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 45px);
}

.title {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 12px;
  padding: 8px 16px;
  border-bottom: 1px solid var(--fm-border);
}

h1 {
  margin: 0;
  font-size: 16px;
}

.meta {
  color: var(--fm-muted);
  font-size: 13px;
}

.actions {
  display: flex;
  gap: 10px;
  align-items: baseline;
  margin-left: auto;
  font-size: 13px;
}

.actions button {
  font-size: 12px;
}

.layout-note {
  color: var(--fm-muted);
}

.map {
  flex: 1;
  min-height: 0;
}

.view-page.embed {
  height: 100vh;
}

.waiting {
  margin: 2rem;
  color: var(--fm-muted);
}

.error {
  margin: 2rem;
  color: var(--fm-error);
}
</style>
