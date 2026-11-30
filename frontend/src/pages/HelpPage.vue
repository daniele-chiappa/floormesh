<script setup lang="ts">
/**
 * `/help` and `/help/<guide>#<section>`: FloorMesh's guides, those of the version installed,
 * served by the instance (no Internet needed). The index lists the guides, then the
 * decisions; a guide shows with its sections beside it, and opens at the section its
 * address names. The guides are in English: the page says so in another language, and
 * marks them `lang="en"`.
 */
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import type { HelpGuide } from '@floormesh/contracts'

import { fetchGuide, fetchGuides } from '@/api/help'
import { ApiError } from '@/api/http'
import { currentLocale } from '@/i18n'
import { renderGuide, type GuideHeading } from '@/lib/help'
import { usePageSubject } from '@/lib/page-title'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const name = computed(() => {
  const guide = route.params.guide
  return (Array.isArray(guide) ? guide.join('/') : (guide ?? '')) || null
})
const guides = ref<HelpGuide[] | null>(null)
const shown = ref<{ name: string; title: string; html: string; headings: GuideHeading[] } | null>(
  null,
)
const missing = ref(false)
const failure = ref<string | null>(null)
const article = ref<HTMLElement | null>(null)

const inEnglish = computed(() => currentLocale() !== 'en')
const sections = computed(() => shown.value?.headings.filter((h) => h.depth === 2) ?? [])
const ofKind = (kind: HelpGuide['kind']) => (guides.value ?? []).filter((g) => g.kind === kind)

usePageSubject(() => shown.value?.title)

async function load(): Promise<void> {
  failure.value = null
  missing.value = false
  const wanted = name.value
  try {
    if (wanted === null) {
      shown.value = null
      guides.value ??= (await fetchGuides()).guides
      return
    }
    const page = await fetchGuide(wanted)
    if (wanted !== name.value) return // another guide was asked for meanwhile
    shown.value = { name: page.name, title: page.title, ...renderGuide(page.markdown, page.name) }
    await nextTick()
    openSection()
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) missing.value = true
    else failure.value = error instanceof Error ? error.message : String(error)
  }
}

/** Scroll to the section the address names, and move the focus there. */
function openSection(): void {
  const id = decodeURIComponent(route.hash.slice(1))
  const target = id ? document.getElementById(id) : null
  if (target && article.value?.contains(target)) {
    target.setAttribute('tabindex', '-1')
    target.scrollIntoView()
    target.focus({ preventScroll: true })
  } else if (!id) window.scrollTo({ top: 0 })
}

/** A link to another guide stays in the page; one elsewhere opens as written. */
function follow(event: MouseEvent): void {
  const link = (event.target as Element | null)?.closest('a')
  const href = link?.getAttribute('href')
  if (!href || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey) return
  if (href.startsWith('/help/')) {
    event.preventDefault()
    void router.push(href)
  } else if (href.startsWith('#')) {
    event.preventDefault()
    void router.push({ hash: href })
  }
}

watch(name, () => void load(), { immediate: true })
watch(
  () => route.hash,
  () => void nextTick(openSection),
)
</script>

<template>
  <main class="page help">
    <p v-if="name" class="back">
      <RouterLink :to="{ name: 'help' }">{{ t('help.all') }}</RouterLink>
    </p>
    <h1 v-if="!name">{{ t('help.title') }}</h1>
    <p v-if="inEnglish" class="language" data-in-english>{{ t('help.inEnglish') }}</p>

    <p v-if="failure" role="alert" class="error">{{ failure }}</p>
    <p v-else-if="missing" role="alert" class="error">{{ t('help.missing', { name }) }}</p>

    <template v-else-if="!name">
      <p>{{ t('help.intro') }}</p>
      <p v-if="guides === null" class="muted">{{ t('help.loading') }}</p>
      <p v-else-if="!guides.length" class="muted">{{ t('help.none') }}</p>
      <template v-else>
        <h2>{{ t('help.guides') }}</h2>
        <ul class="guides" data-guides>
          <li v-for="guide in ofKind('guide')" :key="guide.name">
            <RouterLink :to="`/help/${guide.name}`" lang="en">{{ guide.title }}</RouterLink>
          </li>
        </ul>
        <details v-if="ofKind('decision').length" class="decisions">
          <summary>
            <h2>{{ t('help.decisions') }}</h2>
          </summary>
          <p class="muted">{{ t('help.decisionsAbout') }}</p>
          <ul class="guides" data-decisions>
            <li v-for="guide in ofKind('decision')" :key="guide.name">
              <RouterLink :to="`/help/${guide.name}`" lang="en">{{ guide.title }}</RouterLink>
            </li>
          </ul>
        </details>
      </template>
    </template>

    <p v-else-if="!shown" class="muted">{{ t('help.loading') }}</p>
    <div v-else class="layout">
      <nav v-if="sections.length > 1" class="contents" :aria-label="t('help.contents')">
        <h2>{{ t('help.contents') }}</h2>
        <ul lang="en">
          <li v-for="section in sections" :key="section.id">
            <a :href="`#${section.id}`" @click.prevent="router.push({ hash: `#${section.id}` })">{{
              section.text
            }}</a>
          </li>
        </ul>
      </nav>
      <!-- eslint-disable-next-line vue/no-v-html -- the instance's own guides, sanitized -->
      <article
        ref="article"
        class="guide"
        lang="en"
        :data-guide="shown.name"
        @click="follow"
        v-html="shown.html"
      />
    </div>
  </main>
</template>

<style scoped>
.help {
  max-width: 72rem;
  overflow-wrap: anywhere;
}

.back {
  margin: 0 0 0.5rem;
}

.language {
  margin: 0 0 1rem;
  padding: 0.5rem 0.75rem;
  border-left: 3px solid var(--fm-accent);
  background: var(--fm-surface);
}

.guides {
  columns: 2 18rem;
  padding-left: 1.25rem;
}

.guides li {
  break-inside: avoid;
  margin: 0 0 0.35rem;
}

.guides a {
  display: inline-block;
  min-height: 24px;
}

.decisions summary {
  cursor: pointer;
}

.decisions summary h2 {
  display: inline;
}

.layout {
  display: grid;
  grid-template-columns: minmax(12rem, 16rem) minmax(0, 1fr);
  gap: 2rem;
  align-items: start;
}

.contents {
  position: sticky;
  top: 1rem;
  max-height: calc(100vh - 2rem);
  overflow: auto;
}

.contents h2 {
  margin: 0 0 0.5rem;
  font-size: 1rem;
}

.contents ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.contents a {
  display: block;
  min-height: 24px;
  padding: 2px 0;
}

.guide {
  min-width: 0;
  line-height: 1.55;
}

.guide :deep(h1) {
  margin-top: 0;
}

.guide :deep(h2),
.guide :deep(h3) {
  scroll-margin-top: 1rem;
}

.guide :deep(:is(h1, h2, h3, h4):focus) {
  outline: none;
}

.guide :deep(pre) {
  overflow-x: auto;
  padding: 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  background: var(--fm-surface);
  overflow-wrap: normal;
}

.guide :deep(code) {
  font-size: 0.9em;
}

.guide :deep(table) {
  display: block;
  max-width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
}

.guide :deep(th),
.guide :deep(td) {
  padding: 4px 8px;
  border: 1px solid var(--fm-border);
  text-align: left;
  vertical-align: top;
}

.guide :deep(blockquote) {
  margin-left: 0;
  padding-left: 1rem;
  border-left: 3px solid var(--fm-border);
  color: var(--fm-muted);
}

.guide :deep(.unlinked) {
  text-decoration: underline dotted;
}

@media (max-width: 48rem) {
  .layout {
    grid-template-columns: minmax(0, 1fr);
    gap: 1rem;
  }

  .contents {
    position: static;
    max-height: none;
  }
}
</style>
