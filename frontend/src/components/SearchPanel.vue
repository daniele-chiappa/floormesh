<script setup lang="ts">
/**
 * Search in the view (ADR-0040): its storage locations' codes, the articles they hold and
 * the entities it shows, as its spec offers them. What is found shows on the map: a
 * location or an entity, or every location holding an article.
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import type { LiveTarget } from '@/api/live'
import { searchView } from '@/api/search'
import type { SearchHit, SearchProvider, SearchResults, ViewSearch } from '@floormesh/contracts'
import { formatNumber } from '@/lib/format'

const props = defineProps<{
  target: LiveTarget
  search: ViewSearch
  /** Milliseconds of quiet typing before it looks. */
  wait?: number
}>()
const emit = defineEmits<{ show: [hits: SearchHit[]] }>()
const { t } = useI18n()

const query = ref('')
const found = ref<SearchResults | null>(null)
const failure = ref<string | null>(null)
const busy = ref(false)

const placeholder = computed(() => {
  const what = [
    props.search.locations && t('searchPanel.looksFor.locations'),
    props.search.articles && t('searchPanel.looksFor.articles'),
    props.search.entities && t('searchPanel.looksFor.entities'),
  ].filter(Boolean)
  return what.length ? `${what.join(', ')}…`.replace(/^./, (c) => c.toUpperCase()) : ''
})

let timer: ReturnType<typeof setTimeout> | undefined
let asked = 0
onBeforeUnmount(() => clearTimeout(timer))

watch(query, (text) => {
  clearTimeout(timer)
  if (!text.trim()) {
    found.value = null
    failure.value = null
    return
  }
  timer = setTimeout(() => void look(text.trim()), props.wait ?? 300)
})

async function look(text: string): Promise<void> {
  const mine = ++asked
  busy.value = true
  try {
    const answer = await searchView(props.target, text)
    if (mine !== asked) return // a later query was asked meanwhile
    found.value = answer
    failure.value = null
  } catch (error) {
    if (mine === asked) failure.value = error instanceof Error ? error.message : String(error)
  } finally {
    if (mine === asked) busy.value = false
  }
}

function of(provider: SearchProvider): SearchHit[] {
  return found.value?.hits.filter((h) => h.provider === provider) ?? []
}

/** Articles, by article: each with the locations holding it. */
const articles = computed(() => {
  const groups = new Map<string, SearchHit[]>()
  for (const hit of of('articles')) groups.set(hit.label, [...(groups.get(hit.label) ?? []), hit])
  return [...groups].map(([article, hits]) => ({ article, hits }))
})

const sections = computed(() => ({
  locations: of('locations'),
  entities: of('entities'),
}))

const nothing = computed(
  () => found.value !== null && !found.value.hits.length && !found.value.problems.length,
)

function more(provider: SearchProvider): boolean {
  return found.value?.more.includes(provider) ?? false
}
</script>

<template>
  <div class="search-panel">
    <input
      v-model="query"
      type="search"
      name="search"
      :placeholder="placeholder"
      :aria-label="t('searchPanel.label')"
      autocomplete="off"
    />
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <ul v-if="found?.problems.length" class="problems" role="alert">
      <li v-for="problem in found.problems" :key="problem">{{ problem }}</li>
    </ul>
    <p v-if="nothing" class="muted" data-nothing>
      {{ t('searchPanel.nothing', { query: found?.query ?? '' }) }}
    </p>
    <p v-else-if="busy && !found" class="muted">{{ t('searchPanel.looking') }}</p>

    <section v-if="sections.locations.length" data-provider="locations">
      <h4>{{ t('searchPanel.locations') }}</h4>
      <ul>
        <li v-for="hit in sections.locations" :key="`${hit.map}:${hit.code}`" :data-code="hit.code">
          <button type="button" class="hit" @click="emit('show', [hit])">
            <code>{{ hit.label }}</code>
          </button>
          <span class="detail">{{ hit.detail }} · {{ hit.floor }}</span>
        </li>
      </ul>
      <p v-if="more('locations')" class="muted">{{ t('searchPanel.more.locations') }}</p>
    </section>

    <section v-if="articles.length" data-provider="articles">
      <h4>{{ t('searchPanel.articles') }}</h4>
      <div
        v-for="group in articles"
        :key="group.article"
        class="article"
        :data-article="group.article"
      >
        <p class="group">
          <strong>{{ group.article }}</strong>
          <span class="muted">
            {{
              t(
                'searchPanel.inLocations',
                { n: formatNumber(group.hits.length) },
                group.hits.length,
              )
            }}
          </span>
          <button
            v-if="group.hits.length > 1"
            type="button"
            class="all"
            name="show-all"
            @click="emit('show', group.hits)"
          >
            {{ t('searchPanel.showAll') }}
          </button>
        </p>
        <ul>
          <li v-for="hit in group.hits" :key="`${hit.map}:${hit.code}`" :data-code="hit.code">
            <button type="button" class="hit" @click="emit('show', [hit])">
              <code>{{ hit.code }}</code>
            </button>
            <span class="detail">{{ [hit.detail, hit.floor].filter(Boolean).join(' · ') }}</span>
          </li>
        </ul>
      </div>
      <p v-if="more('articles')" class="muted">{{ t('searchPanel.more.articles') }}</p>
    </section>

    <section v-if="sections.entities.length" data-provider="entities">
      <h4>{{ t('searchPanel.entities') }}</h4>
      <ul>
        <li
          v-for="hit in sections.entities"
          :key="hit.entity ?? hit.label"
          :data-entity="hit.entity"
        >
          <button type="button" class="hit" @click="emit('show', [hit])">{{ hit.label }}</button>
          <span class="detail">{{ [hit.detail, hit.floor].filter(Boolean).join(' · ') }}</span>
        </li>
      </ul>
      <p v-if="more('entities')" class="muted">{{ t('searchPanel.more.entities') }}</p>
    </section>
  </div>
</template>

<style scoped>
.search-panel {
  font-size: 12px;
}

input {
  width: 100%;
  box-sizing: border-box;
  margin-bottom: 6px;
}

h4 {
  margin: 8px 0 2px;
  color: var(--fm-muted);
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

li {
  display: flex;
  flex-wrap: wrap;
  gap: 0 6px;
  align-items: baseline;
  padding: 2px 0;
  border-bottom: 1px solid var(--fm-border);
}

.hit {
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-fg);
  font-weight: 600;
  font-size: 12px;
  cursor: pointer;
}

.hit:hover {
  color: var(--fm-accent);
}

.detail {
  color: var(--fm-muted);
}

.article .group {
  display: flex;
  gap: 6px;
  align-items: baseline;
  margin: 4px 0 2px;
}

.article ul {
  padding-left: 10px;
}

.all {
  margin-left: auto;
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  font-size: 12px;
  cursor: pointer;
}

.problems,
.error {
  color: var(--fm-error);
}
</style>
