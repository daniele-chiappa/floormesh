<script setup lang="ts">
/**
 * Home. Everyone signed in finds the views they read; whoever builds finds first what to
 * make (a map, a view, a device connected) and the maps whose draft is ahead of what
 * viewers see. A line at the bottom says whether the server answers, and its version.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { fetchHealth } from '@/api/health'
import { listMaps } from '@/api/maps'
import { listViews } from '@/api/views'
import type { MapInfo, ViewInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'

type ServerState =
  { kind: 'checking' } | { kind: 'ok'; version: string } | { kind: 'unreachable'; reason: string }

/** How many drafts the home lists; the rest are on the maps' page. */
const DRAFTS = 5
const BRAND = 'FloorMesh'

const { t } = useI18n()
const session = useSession()
const server = ref<ServerState>({ kind: 'checking' })
const views = ref<ViewInfo[] | null>(null)
const maps = ref<MapInfo[]>([])
const controller = new AbortController()

const user = computed(() => session.user)
const canConnect = computed(() => user.value?.can_manage_connectors ?? false)
const builds = computed(
  () =>
    !!user.value &&
    (user.value.can_create_maps ||
      user.value.can_create_views ||
      canConnect.value ||
      maps.value.some((m) => m.access === 'write' || m.access === 'admin')),
)

/** Maps the person may edit whose draft viewers do not see yet, the latest first. */
const drafts = computed(() =>
  maps.value
    .filter((m) => (m.access === 'write' || m.access === 'admin') && m.draft)
    .filter((m) => !m.published || m.draft!.number > m.published.number)
    .sort((a, b) => b.updated_at.localeCompare(a.updated_at)),
)

onMounted(async () => {
  try {
    const health = await fetchHealth(controller.signal)
    server.value = { kind: 'ok', version: health.version }
  } catch (error) {
    if (controller.signal.aborted) return
    server.value = {
      kind: 'unreachable',
      reason: error instanceof Error ? error.message : String(error),
    }
    return
  }
  await session.load()
  if (!session.signedIn) return
  const [readable, all] = await Promise.all([listViews(), listMaps().catch(() => [])])
  views.value = readable
  maps.value = all
})

onBeforeUnmount(() => controller.abort())
</script>

<template>
  <main class="home">
    <h1>{{ BRAND }}</h1>
    <p class="tagline">{{ t('home.tagline') }}</p>

    <nav v-if="builds" class="actions" :aria-label="t('home.actions')">
      <RouterLink v-if="user?.can_create_maps" class="action primary" :to="{ name: 'map-new' }">{{
        t('home.newMap')
      }}</RouterLink>
      <RouterLink v-if="user?.can_create_views" class="action" :to="{ name: 'view-new' }">{{
        t('home.newView')
      }}</RouterLink>
      <RouterLink
        v-if="canConnect"
        class="action"
        :to="{ name: 'connectors', query: { new: '1' } }"
        >{{ t('home.connect') }}</RouterLink
      >
    </nav>

    <section v-if="builds && drafts.length" class="drafts" aria-labelledby="drafts-title">
      <h2 id="drafts-title">{{ t('home.drafts.title') }}</h2>
      <ul class="rows">
        <li v-for="m in drafts.slice(0, DRAFTS)" :key="m.slug">
          <RouterLink :to="{ name: 'map', params: { slug: m.slug } }">{{ m.title }}</RouterLink>
          <span class="meta">{{
            m.published
              ? t('home.drafts.ahead', { draft: m.draft!.number, published: m.published.number })
              : t('home.drafts.never', { draft: m.draft!.number })
          }}</span>
          <RouterLink
            v-if="m.draft!.floors.length"
            class="open"
            :to="{ name: 'map-edit', params: { slug: m.slug, floor: m.draft!.floors[0] } }"
            >{{ t('home.drafts.open') }}</RouterLink
          >
        </li>
      </ul>
      <p v-if="drafts.length > DRAFTS" class="more">
        <RouterLink :to="{ name: 'maps' }">{{ t('home.drafts.more') }}</RouterLink>
      </p>
    </section>

    <section v-if="views" class="views" aria-labelledby="views-title">
      <h2 id="views-title">{{ t('home.views.title') }}</h2>
      <ul class="rows">
        <li v-for="v in views" :key="v.slug">
          <RouterLink :to="{ name: 'view', params: { viewId: v.slug } }">{{ v.title }}</RouterLink>
          <span class="meta"
            >{{ t(`visibility.${v.visibility}`) }} · {{ t(`access.${v.access}`) }}</span
          >
        </li>
        <li v-if="!views.length" class="meta">{{ t('home.views.none') }}</li>
      </ul>
    </section>
    <p v-else-if="session.loaded && !session.signedIn">
      <RouterLink :to="{ name: 'login' }">{{ t('home.signIn') }}</RouterLink>
    </p>

    <p class="status" :data-state="server.kind" role="status">
      <template v-if="server.kind === 'checking'">{{ t('home.server.checking') }}</template>
      <template v-else-if="server.kind === 'ok'">{{
        t('home.server.ok', { version: server.version })
      }}</template>
      <template v-else>{{ t('home.server.unreachable', { reason: server.reason }) }}</template>
    </p>
  </main>
</template>

<style scoped>
.home {
  max-width: 40rem;
  margin: 8vh auto 0;
  padding: 0 1rem;
}

h1 {
  margin: 0;
  font-size: 2rem;
  letter-spacing: -0.02em;
}

.tagline,
.meta {
  color: var(--fm-muted);
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 1.5rem 0 0.5rem;
}

.action {
  display: inline-flex;
  align-items: center;
  min-height: 36px;
  padding: 0 14px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  text-decoration: none;
}

.action.primary {
  border-color: var(--fm-accent);
  background: var(--fm-accent);
  color: var(--fm-on-accent);
}

.rows {
  padding: 0;
  list-style: none;
}

.rows li {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  align-items: baseline;
  justify-content: space-between;
  padding: 10px 12px;
  margin-bottom: 6px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 6px;
}

.meta {
  font-size: 0.85rem;
}

.drafts .meta {
  flex: 1;
}

.more {
  margin-top: 0;
  font-size: 0.9rem;
}

.status {
  margin-top: 2rem;
  color: var(--fm-muted);
  font-size: 0.8rem;
}

.status[data-state='unreachable'] {
  color: var(--fm-error);
}
</style>
