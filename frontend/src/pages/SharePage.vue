<script setup lang="ts">
/** `/s/:token`: a public view through a share link, without signing in; `?embed=1` for the map only. */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import { fetchSharedScene, openShare } from '@/api/views'
import LiveMap from '@/components/LiveMap.vue'
import type { SharedView } from '@floormesh/contracts'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const token = String(route.params.token)
const shared = ref<SharedView | null>(null)
const needsPassword = ref(false)
const password = ref('')
const accepted = ref<string | undefined>(undefined)
const error = ref<string | null>(null)
const embed = computed(() => route.query.embed === '1' || shared.value?.embed === true)

async function open(candidate?: string): Promise<void> {
  error.value = null
  try {
    shared.value = await openShare(token, candidate)
    accepted.value = candidate
    needsPassword.value = false
  } catch (failure) {
    if (failure instanceof ApiError && failure.passwordRequired) {
      needsPassword.value = true
      if (candidate) error.value = failure.message
    } else if (failure instanceof ApiError && failure.status === 404) {
      error.value = t('sharePage.notFound')
    } else {
      error.value = t('sharePage.cannotOpen', {
        why: failure instanceof Error ? failure.message : String(failure),
      })
    }
  }
}

/** The instant replayed goes in the URL (`?at=`), so that a link reopens it. */
function replayed(at: string | null): void {
  const query = { ...route.query }
  delete query.at
  void router.replace({ query: at ? { ...query, at } : query })
}

onMounted(() => open())
</script>

<template>
  <main class="share-page" :class="{ embed }">
    <form v-if="needsPassword" class="password" @submit.prevent="open(password)">
      <p>{{ t('sharePage.protected') }}</p>
      <label>
        {{ t('sharePage.password') }}
        <input v-model="password" name="password" type="password" autocomplete="off" required />
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit">{{ t('sharePage.open') }}</button>
    </form>
    <p v-else-if="error" class="error" role="alert">{{ error }}</p>
    <template v-else-if="shared">
      <div v-if="!embed" class="title">
        <h1>{{ shared.title }}</h1>
      </div>
      <LiveMap
        class="map"
        :target="{ share: token, ...(accepted ? { password: accepted } : {}) }"
        :layers="shared.layers"
        :camera="shared.camera"
        :mode="shared.mode"
        :walls="shared.walls"
        :load-scene="(floor) => fetchSharedScene(token, floor, accepted)"
        :embed="embed"
        :replay="shared.replay"
        :default-layout="shared.layout"
        :locations="shared.locations"
        :search="shared.search"
        :at="typeof route.query.at === 'string' ? route.query.at : null"
        @at="replayed"
      />
    </template>
  </main>
</template>

<style scoped>
.share-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
}

.title {
  padding: 8px 16px;
  background: var(--fm-surface);
  border-bottom: 1px solid var(--fm-border);
}

h1 {
  margin: 0;
  font-size: 16px;
}

.map {
  flex: 1;
  min-height: 0;
}

.password {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 280px;
  margin: 20vh auto 0;
  padding: 20px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
}

label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
}

.error {
  margin: 2rem auto;
  color: var(--fm-error);
  text-align: center;
}
</style>
