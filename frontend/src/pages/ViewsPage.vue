<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { listViews } from '@/api/views'
import HelpLink from '@/components/HelpLink.vue'
import type { ViewInfo } from '@floormesh/contracts'
import { useSession } from '@/stores/session'

const { t } = useI18n()
const session = useSession()
const views = ref<ViewInfo[]>([])

onMounted(async () => {
  views.value = await listViews()
})
</script>

<template>
  <main class="page">
    <div class="section-head">
      <h1>{{ t('viewsPage.title') }}</h1>
      <HelpLink guide="views" :topic="t('viewsPage.title')" />
    </div>
    <section class="card">
      <table class="list-table">
        <thead>
          <tr>
            <th>{{ t('viewsPage.columns.view') }}</th>
            <th>{{ t('viewsPage.columns.maps') }}</th>
            <th>{{ t('viewsPage.columns.people') }}</th>
            <th>{{ t('viewsPage.columns.visibility') }}</th>
            <th>{{ t('viewsPage.columns.access') }}</th>
            <th />
          </tr>
        </thead>
        <tbody>
          <tr v-for="v in views" :key="v.slug">
            <td>
              <RouterLink :to="{ name: 'view', params: { viewId: v.slug } }">{{
                v.title
              }}</RouterLink>
              <span class="muted"> · {{ v.slug }}</span>
            </td>
            <td>{{ v.spec.maps.join(', ') }}</td>
            <td>{{ t(`viewsPage.persons.${v.spec.privacy.persons}`) }}</td>
            <td>{{ t(`visibility.${v.visibility}`) }}</td>
            <td>{{ t(`access.${v.access}`) }}</td>
            <td>
              <RouterLink
                v-if="v.access === 'write' || v.access === 'admin'"
                :to="{ name: 'view-edit', params: { slug: v.slug } }"
              >
                {{ t('viewsPage.edit') }}
              </RouterLink>
            </td>
          </tr>
          <tr v-if="!views.length">
            <td colspan="6" class="muted">{{ t('viewsPage.none') }}</td>
          </tr>
        </tbody>
      </table>
      <div v-if="session.user?.can_create_views" class="actions">
        <RouterLink :to="{ name: 'view-new' }"
          ><button class="primary" type="button">{{ t('viewsPage.new') }}</button></RouterLink
        >
      </div>
    </section>
  </main>
</template>
