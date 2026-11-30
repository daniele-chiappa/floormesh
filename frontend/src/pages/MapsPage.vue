<script setup lang="ts">
/**
 * The maps a person reads: what each is, where it stands (published, a draft in progress),
 * who sees it and what the person may do with it; found by title or address, sorted by
 * title or by the last change. «New map» leads to the guided creation (`/maps/new`).
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { listMaps } from '@/api/maps'
import HelpLink from '@/components/HelpLink.vue'
import type { MapInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'

const { t, locale } = useI18n()
const session = useSession()
const maps = ref<MapInfo[] | null>(null)
const query = ref('')
const order = ref<'title' | 'changed'>('title')

onMounted(async () => {
  maps.value = await listMaps()
})

const shown = computed(() => {
  const words = query.value.trim().toLowerCase()
  const found = (maps.value ?? []).filter(
    (m) => !words || m.title.toLowerCase().includes(words) || m.slug.includes(words),
  )
  return order.value === 'title'
    ? found.sort((a, b) => a.title.localeCompare(b.title, locale.value))
    : found.sort((a, b) => b.updated_at.localeCompare(a.updated_at))
})

/** Where a map stands, in words: published (and which floors), a draft in progress. */
function state(m: MapInfo): string {
  const parts: string[] = []
  if (m.published) {
    parts.push(
      t('maps.state.published', {
        version: m.published.number,
        floors: m.published.floors.join(', '),
      }),
    )
    if (m.draft && m.draft.number > m.published.number) {
      parts.push(t('maps.state.ahead', { version: m.draft.number }))
    }
  } else if (m.draft) {
    parts.push(t('maps.state.draftOnly', { version: m.draft.number }))
  } else {
    parts.push(t('maps.state.nothing'))
  }
  return parts.join(' · ')
}
</script>

<template>
  <main class="page">
    <div class="heading">
      <div>
        <div class="section-head">
          <h1>{{ t('maps.title') }}</h1>
          <HelpLink guide="maps" section="in-the-web-client" :topic="t('maps.title')" />
        </div>
        <p class="about">{{ t('maps.about') }}</p>
      </div>
      <RouterLink
        v-if="session.user?.can_create_maps"
        class="button primary"
        :to="{ name: 'map-new' }"
        >{{ t('maps.new') }}</RouterLink
      >
    </div>

    <section class="card">
      <div class="tools">
        <label class="search">
          {{ t('maps.search') }}
          <input
            v-model="query"
            name="query"
            type="search"
            autocomplete="off"
            :placeholder="t('maps.searchPlaceholder')"
          />
        </label>
        <label>
          {{ t('maps.sort.label') }}
          <select v-model="order" name="order">
            <option value="title">{{ t('maps.sort.title') }}</option>
            <option value="changed">{{ t('maps.sort.changed') }}</option>
          </select>
        </label>
      </div>
      <div class="scroll">
        <table class="list-table">
          <thead>
            <tr>
              <th>{{ t('maps.columns.map') }}</th>
              <th>{{ t('maps.columns.state') }}</th>
              <th>{{ t('maps.columns.visibility') }}</th>
              <th>{{ t('maps.columns.access') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="m in shown" :key="m.slug">
              <td>
                <RouterLink :to="{ name: 'map', params: { slug: m.slug } }">{{
                  m.title
                }}</RouterLink>
                <span class="muted">{{ ` · ${m.slug}` }}</span>
              </td>
              <td>{{ state(m) }}</td>
              <td>{{ t(`visibility.${m.visibility}`) }}</td>
              <td>{{ t(`access.${m.access}`) }}</td>
            </tr>
            <tr v-if="maps && !shown.length">
              <td colspan="4" class="muted">
                {{ maps.length ? t('maps.noMatch', { query: query.trim() }) : t('maps.none') }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </main>
</template>

<style scoped>
.heading {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  align-items: flex-start;
  justify-content: space-between;
}

.about {
  margin: 4px 0 0;
  color: var(--fm-muted);
}

.button {
  display: inline-flex;
  align-items: center;
  min-height: 36px;
  padding: 0 14px;
  border-radius: 6px;
  text-decoration: none;
}

.button.primary {
  background: var(--fm-accent);
  color: var(--fm-on-accent);
}

.tools {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}

.tools label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 14px;
}

.search {
  flex: 1;
  min-width: 12rem;
}

.scroll {
  overflow-x: auto;
}
</style>
