<script setup lang="ts">
/**
 * An entity's Asset Administration Shell (ADR-0049), in its window's Asset tab: the
 * digital nameplate open, then technical data, the documents of its handover
 * documentation and any other submodel, each a section to open. The files the shell
 * holds are served by the server (pictures shown, PDFs opened, others downloaded);
 * a file named by a URL links to it. Read once when the tab opens. A text in several
 * languages is shown in the reader's, as the browser lists them, and follows the
 * browser when they change.
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

import { fetchEntityShell, shellFileUrl } from '@/api/aas'
import { ApiError } from '@/api/http'
import type { EntityShell } from '@floormesh/contracts'
import {
  designation,
  documents,
  fileLink,
  fileName,
  isImage,
  kindOf,
  label,
  ordered,
  readerLanguages,
  rows,
  submodelsOf,
} from '@/lib/aas'
import { formatDate } from '@/lib/format'

const props = defineProps<{
  view: string
  entityId: string
}>()

const { t } = useI18n()

const shell = ref<EntityShell | null>(null)
const failure = ref<string | null>(null)
const missing = ref(false)

async function load(): Promise<void> {
  const asked = props.entityId
  shell.value = null
  failure.value = null
  missing.value = false
  try {
    const found = await fetchEntityShell(props.view, asked)
    if (props.entityId === asked) shell.value = found
  } catch (error) {
    if (props.entityId !== asked) return
    if (error instanceof ApiError && error.status === 404) missing.value = true
    else failure.value = error instanceof Error ? error.message : String(error)
  }
}

watch(() => [props.view, props.entityId], load, { immediate: true })

const languages = ref(readerLanguages())

function languageChanged(): void {
  languages.value = readerLanguages()
}

onMounted(() => window.addEventListener('languagechange', languageChanged))
onBeforeUnmount(() => window.removeEventListener('languagechange', languageChanged))

const held = computed(() => new Set(shell.value?.files.map((f) => f.path) ?? []))

function link(path: string): string | null {
  return fileLink(path, held.value, (p) => shellFileUrl(props.view, props.entityId, p))
}

const sections = computed(() =>
  ordered(submodelsOf(shell.value?.environment ?? {})).map((submodel, index) => {
    const kind = kindOf(submodel)
    return {
      key: submodel.id ?? `${index}`,
      name: submodel.idShort ?? '',
      kind,
      title:
        kind === 'other'
          ? label(submodel, languages.value, index)
          : t(`entityAsset.titles.${kind}`),
      rows: kind === 'documentation' ? [] : rows(submodel.submodelElements, languages.value),
      documents: kind === 'documentation' ? documents(submodel, languages.value) : [],
    }
  }),
)

/** What the asset is: its nameplate's designation, or the shell's name. */
const title = computed(() => {
  const found = shell.value
  if (!found) return ''
  return designation(submodelsOf(found.environment), languages.value) ?? found.id_short ?? found.id
})

/** The asset's picture: the first image of its nameplate or technical data. */
const picture = computed(() => {
  for (const section of sections.value) {
    if (section.kind !== 'nameplate' && section.kind !== 'technical') continue
    for (const row of section.rows) {
      if (row.file && isImage(row.file.contentType) && held.value.has(row.file.path)) {
        return link(row.file.path)
      }
    }
  }
  return null
})

const source = computed(() => {
  const from = shell.value?.source ?? ''
  if (from === 'upload') return t('entityAsset.upload')
  const connector = /^connector:(.*)$/.exec(from)
  return connector ? t('entityAsset.connector', { name: connector[1] }) : from
})
</script>

<template>
  <div class="entity-asset">
    <p v-if="missing" class="muted">{{ t('entityAsset.missing') }}</p>
    <p v-else-if="failure" class="error" role="alert">{{ failure }}</p>
    <p v-else-if="!shell" class="muted">{{ t('entityAsset.loading') }}</p>
    <template v-else>
      <header>
        <img v-if="picture" :src="picture" alt="" class="picture" loading="lazy" />
        <div>
          <strong>{{ title }}</strong>
          <span class="muted id">{{ shell.global_asset_id ?? shell.id }}</span>
        </div>
      </header>
      <details
        v-for="s in sections"
        :key="s.key"
        :open="s.kind === 'nameplate'"
        :data-submodel="s.name"
      >
        <summary>{{ s.title }}</summary>
        <ul v-if="s.kind === 'documentation'" class="documents">
          <li v-for="(d, i) in s.documents" :key="i">
            <span>{{ d.title }}</span>
            <template v-for="f in d.files" :key="f.path">
              <a
                v-if="link(f.path)"
                :href="link(f.path)!"
                target="_blank"
                rel="noopener noreferrer"
                >{{ fileName(f.path) }}</a
              >
              <span v-else class="muted">{{
                t('entityAsset.notHeld', { name: fileName(f.path) })
              }}</span>
            </template>
          </li>
          <li v-if="!s.documents.length" class="muted">{{ t('entityAsset.noDocument') }}</li>
        </ul>
        <dl v-else>
          <template v-for="(r, i) in s.rows" :key="i">
            <dt v-if="r.group" class="group" :style="{ paddingLeft: `${r.depth * 10}px` }">
              {{ r.label }}
            </dt>
            <template v-else>
              <dt :style="{ paddingLeft: `${r.depth * 10}px` }">{{ r.label }}</dt>
              <dd v-if="r.file && link(r.file.path) && isImage(r.file.contentType)">
                <a :href="link(r.file.path)!" target="_blank" rel="noopener noreferrer"
                  ><img :src="link(r.file.path)!" :alt="r.label" loading="lazy"
                /></a>
              </dd>
              <dd v-else-if="r.file && link(r.file.path)">
                <a :href="link(r.file.path)!" target="_blank" rel="noopener noreferrer">{{
                  fileName(r.file.path)
                }}</a>
              </dd>
              <dd v-else-if="r.file" class="muted">
                {{ t('entityAsset.notHeld', { name: fileName(r.file.path) }) }}
              </dd>
              <dd v-else>{{ r.value }}</dd>
            </template>
          </template>
          <template v-if="!s.rows.length">
            <dt class="group muted">{{ t('entityAsset.nothing') }}</dt>
          </template>
        </dl>
      </details>
      <p class="muted from">
        {{ t('entityAsset.from', { source, date: formatDate(shell.updated_at) }) }}
      </p>
    </template>
  </div>
</template>

<style scoped>
.entity-asset {
  max-width: 320px;
  max-height: 220px; /* the window stands above its entity: short, it stays on the map */
  overflow: auto;
  font-size: 12px;
}

header {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
}

header div {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.id {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.picture {
  width: 48px;
  height: 48px;
  object-fit: contain;
  border-radius: 4px;
  background: var(--fm-surface);
}

details {
  border-top: 1px solid var(--fm-border);
  padding: 4px 0;
}

summary {
  cursor: pointer;
  font-weight: 600;
}

dl {
  display: grid;
  grid-template-columns: minmax(0, 10em) minmax(0, 1fr);
  gap: 2px 10px;
  margin: 4px 0 0;
}

dt {
  color: var(--fm-muted);
}

dt.group {
  grid-column: 1 / -1;
  color: var(--fm-fg);
  font-weight: 600;
}

dd {
  margin: 0;
  overflow-wrap: anywhere;
}

dd img {
  max-width: 96px;
  max-height: 64px;
}

.documents {
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
}

.documents li {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 8px;
  padding: 2px 0;
}

.documents li span:first-child {
  flex-basis: 100%;
}

a {
  color: var(--fm-accent);
}

.from {
  margin: 6px 0 0;
}

.error {
  color: var(--fm-error);
}
</style>
