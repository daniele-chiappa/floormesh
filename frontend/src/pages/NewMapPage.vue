<script setup lang="ts">
/**
 * A new map, in three steps on one page: what it is called and who sees it, how to start,
 * and where that leads — the editor on a ground floor to draw on, the import of a CAD
 * drawing already uploaded and read, or the agent. The id in URLs is made from the title,
 * shown, and changed only when the person asks to.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { createMap, listMaps, saveManifest, saveSketch, uploadFile } from '@/api/maps'
import HelpLink from '@/components/HelpLink.vue'
import { blankManifest, floorSketch, toYaml, type BlankFloor } from '@/lib/documents'
import { freeSlug, SLUG, slugOf } from '@/lib/slug'
import { useSession } from '@/stores/session'

type Start = 'draw' | 'cad' | 'agent'

/** The ground floor's id, from the map's: floor ids are unique across published maps. */
const groundOf = (slug: string) => `${slug.slice(0, 126)}-g` // a floor id has 128 at most
const DRAWINGS = '.dxf,.dwg,.svg'
/** What the import reads; an SVG is a source as it is, from the map's page. */
const IMPORTED = /\.(dxf|dwg)$/i

const { t } = useI18n()
const router = useRouter()
const session = useSession()

const title = ref('')
const slug = ref('')
const slugChosen = ref(false)
const editingSlug = ref(false)
/** `new` is this page's own address: a map there could not be opened. */
const RESERVED = ['new']
const taken = ref<ReadonlySet<string>>(new Set(RESERVED))
const visibility = ref<'private' | 'workspace'>('private')
const start = ref<Start>('draw')
const width = ref(50)
const depth = ref(30)
const file = ref<File | null>(null)
const busy = ref(false)
const error = ref<string | null>(null)
const slugError = ref<string | null>(null)

const agentOn = computed(() => session.user?.agent ?? false)
const suggested = computed(() => freeSlug(slugOf(title.value), taken.value))
watch(
  suggested,
  (made) => {
    if (!slugChosen.value) slug.value = made
  },
  { immediate: true },
)
const slugValid = computed(
  () => SLUG.test(slug.value) && slug.value.length <= 128 && !RESERVED.includes(slug.value),
)
const svg = computed(() => start.value === 'cad' && !!file.value && !IMPORTED.test(file.value.name))
const submitLabel = computed(() => t(`mapNew.submit.${svg.value ? 'svg' : start.value}`))

onMounted(async () => {
  try {
    taken.value = new Set([...RESERVED, ...(await listMaps()).map((m) => m.slug)])
  } catch {
    // the server says so if the id is taken
  }
})

function chooseSlug(event: Event): void {
  slug.value = (event.target as HTMLInputElement).value.trim()
  slugChosen.value = true
  slugError.value = null
}

function pickFile(event: Event): void {
  file.value = (event.target as HTMLInputElement).files?.[0] ?? null
}

/** A drawing's path in the draft, from its name: what the import names its source. */
function drawingPath(name: string): string {
  const safe = name.replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^[^A-Za-z0-9]+/, '')
  return `maps/${safe || 'drawing'}`
}

async function create(): Promise<void> {
  error.value = null
  slugError.value = null
  if (!slugValid.value) {
    editingSlug.value = true
    slugError.value = t('mapNew.name.addressHelp')
    return
  }
  if (start.value === 'cad' && !file.value) {
    error.value = t('mapNew.errors.file')
    return
  }
  if (start.value === 'draw' && !(width.value > 0 && depth.value > 0)) {
    error.value = t('mapNew.errors.size')
    return
  }
  busy.value = true
  try {
    const made = await createMap({
      slug: slug.value,
      title: title.value.trim(),
      visibility: visibility.value,
    })
    const ground = groundOf(made.slug)
    if (start.value === 'draw') {
      const floor: BlankFloor = {
        id: ground,
        name: t('mapNew.groundFloor'),
        elevation: 0,
        width: width.value,
        depth: depth.value,
      }
      const manifest = blankManifest({ site: made.slug, title: made.title, floors: [floor] })
      const { etag } = await saveManifest(made.slug, toYaml(manifest))
      await saveSketch(made.slug, ground, floorSketch(floor), etag)
      await router.push({ name: 'map-edit', params: { slug: made.slug, floor: ground } })
    } else if (start.value === 'cad') {
      const path = drawingPath(file.value!.name)
      await uploadFile(made.slug, path, file.value!)
      await router.push(
        IMPORTED.test(path)
          ? {
              name: 'map-import',
              params: { slug: made.slug },
              query: { file: path, floor: ground, name: t('mapNew.groundFloor'), read: '1' },
            }
          : { name: 'map', params: { slug: made.slug } },
      )
    } else {
      await router.push({ name: 'map', params: { slug: made.slug }, query: { agent: '1' } })
    }
  } catch (failure) {
    if (failure instanceof ApiError && failure.status === 409) {
      // Taken since the page opened: the address made from the title moves on to a free
      // one; one the person wrote stays theirs to change.
      editingSlug.value = true
      const wanted = slug.value
      const others = new Set([...taken.value, wanted])
      taken.value = others
      slugError.value = t('mapNew.name.taken', {
        taken: wanted,
        suggestion: freeSlug(wanted, others),
      })
    } else {
      error.value = failure instanceof ApiError ? failure.message : String(failure)
    }
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="new-map">
    <div class="section-head">
      <h1>{{ t('mapNew.title') }}</h1>
      <HelpLink guide="maps" section="in-the-web-client" :topic="t('mapNew.title')" />
    </div>
    <p class="intro">{{ t('mapNew.intro') }}</p>

    <form @submit.prevent="create">
      <section class="step" aria-labelledby="step-name">
        <h2 id="step-name">
          <span class="number" aria-hidden="true">1</span>{{ t('mapNew.name.step') }}
        </h2>
        <label>
          {{ t('mapNew.name.title') }}
          <input
            v-model="title"
            name="title"
            required
            maxlength="200"
            autocomplete="off"
            :placeholder="t('mapNew.name.placeholder')"
          />
        </label>
        <p v-if="!editingSlug" class="address">
          {{ t('mapNew.name.address') }}
          <code>{{ `/maps/${slug}` }}</code>
          <button type="button" class="link" name="change-address" @click="editingSlug = true">
            {{ t('mapNew.name.change') }}
          </button>
        </p>
        <label v-else>
          {{ t('mapNew.name.address') }}
          <input
            name="slug"
            :value="slug"
            maxlength="128"
            autocomplete="off"
            :aria-invalid="slugError ? 'true' : undefined"
            aria-describedby="slug-help"
            @input="chooseSlug"
          />
          <span id="slug-help" class="help">{{ t('mapNew.name.addressHelp') }}</span>
        </label>
        <p v-if="slugError" class="error" role="alert">{{ slugError }}</p>

        <fieldset>
          <legend>{{ t('mapNew.visibility.label') }}</legend>
          <label v-for="choice of ['private', 'workspace'] as const" :key="choice" class="choice">
            <input v-model="visibility" type="radio" name="visibility" :value="choice" />
            <span>
              <span class="name">{{ t(`mapNew.visibility.${choice}.name`) }}</span>
              <span class="about">{{ t(`mapNew.visibility.${choice}.about`) }}</span>
            </span>
          </label>
        </fieldset>
      </section>

      <section class="step" aria-labelledby="step-start">
        <h2 id="step-start">
          <span class="number" aria-hidden="true">2</span>{{ t('mapNew.start.step') }}
        </h2>
        <fieldset>
          <legend class="visually-hidden">{{ t('mapNew.start.step') }}</legend>
          <label class="choice">
            <input v-model="start" type="radio" name="start" value="draw" />
            <span>
              <span class="name">{{ t('mapNew.start.draw.name') }}</span>
              <span class="about">{{ t('mapNew.start.draw.about') }}</span>
            </span>
          </label>
          <div v-if="start === 'draw'" class="details sizes">
            <label>
              {{ t('mapNew.start.draw.width') }}
              <input v-model.number="width" name="width" type="number" min="1" step="any" />
            </label>
            <label>
              {{ t('mapNew.start.draw.depth') }}
              <input v-model.number="depth" name="depth" type="number" min="1" step="any" />
            </label>
          </div>
          <label class="choice">
            <input v-model="start" type="radio" name="start" value="cad" />
            <span>
              <span class="name">{{ t('mapNew.start.cad.name') }}</span>
              <span class="about">{{ t('mapNew.start.cad.about') }}</span>
            </span>
          </label>
          <div v-if="start === 'cad'" class="details">
            <label>
              {{ t('mapNew.start.cad.file') }}
              <input name="drawing" type="file" :accept="DRAWINGS" @change="pickFile" />
            </label>
          </div>
          <label v-if="agentOn" class="choice">
            <input v-model="start" type="radio" name="start" value="agent" />
            <span>
              <span class="name">{{ t('mapNew.start.agent.name') }}</span>
              <span class="about">{{ t('mapNew.start.agent.about') }}</span>
            </span>
          </label>
        </fieldset>
      </section>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button class="primary" type="submit" :disabled="busy">
          <span class="number" aria-hidden="true">3</span
          >{{ busy ? t('mapNew.busy') : submitLabel }}
        </button>
        <RouterLink :to="{ name: 'maps' }">{{ t('mapNew.cancel') }}</RouterLink>
      </div>
    </form>
  </main>
</template>

<style scoped>
.new-map {
  max-width: 40rem;
  margin: 0 auto;
  padding: 24px 16px 48px;
}

h1 {
  margin: 0;
  font-size: 22px;
}

.intro {
  color: var(--fm-muted);
}

form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.step {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 18px 20px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
}

h2 {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0;
  font-size: 17px;
}

.number {
  display: inline-grid;
  place-items: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--fm-accent);
  color: var(--fm-on-accent);
  font-size: 13px;
  font-weight: 600;
}

button .number {
  margin-right: 8px;
  background: #fff;
  color: var(--fm-accent);
}

label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 14px;
}

fieldset {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  border: 0;
}

legend {
  margin-bottom: 4px;
  padding: 0;
  font-size: 14px;
}

.choice {
  flex-direction: row;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  cursor: pointer;
}

.choice:has(input:checked) {
  border-color: var(--fm-accent);
}

.choice input {
  margin-top: 3px;
}

.choice > span {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.name {
  font-weight: 600;
}

.about,
.help,
.address {
  color: var(--fm-muted);
  font-size: 13px;
}

.address {
  margin: 0;
}

.address code {
  margin: 0 4px;
  color: var(--fm-fg);
}

.details {
  margin: 0 0 4px 34px;
}

.sizes {
  display: flex;
  gap: 12px;
}

.sizes label {
  width: 9rem;
}

.actions {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 0 4px;
}

.primary {
  display: inline-flex;
  align-items: center;
  min-height: 40px;
  padding: 0 16px;
}

.link {
  min-height: 24px; /* a target of 24 px at least (WCAG 2.5.8) */
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-accent);
  text-decoration: underline;
  cursor: pointer;
}

.error {
  margin: 0;
  color: var(--fm-error);
}

@media (max-width: 480px) {
  .details {
    margin-left: 0;
  }

  .sizes {
    flex-direction: column;
  }
}
</style>
