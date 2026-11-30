<script setup lang="ts">
/**
 * The application's header: Views, then what people build and what they manage, each a
 * menu that lists only what the person may use, with a line on what each page is for; and
 * the person's own menu. The menus are disclosure buttons over lists of links: Tab goes
 * through them, the arrows too, Escape closes and gives the focus back.
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import type { Messages } from '@/locales/en'
import { useSession } from '@/stores/session'

type ItemKey = keyof Messages['nav']['items']
type GroupId = 'build' | 'manage'
interface Item {
  key: ItemKey
  /** The routes it covers: the first is where it goes. */
  routes: string[]
}

const BRAND = 'FloorMesh'
const VIEW_ROUTES = ['views', 'view', 'view-new', 'view-edit', 'oee-report', 'baseline-report']

const { t } = useI18n()
const session = useSession()
const route = useRoute()
const router = useRouter()
const root = ref<HTMLElement | null>(null)
const open = ref<GroupId | 'person' | null>(null)

const groups = computed<{ id: GroupId; items: Item[] }[]>(() => {
  const user = session.user
  if (!user) return []
  const build: Item[] = [
    { key: 'maps', routes: ['maps', 'map-new', 'map', 'map-import', 'map-edit'] },
    { key: 'widgets', routes: ['widgets', 'widget-edit'] },
    { key: 'alarms', routes: ['alarms'] },
    { key: 'connectors', routes: ['connectors'] },
  ]
  if (user.can_manage_integrations) build.push({ key: 'integrations', routes: ['integrations'] })
  const manage: Item[] = []
  if (user.can_manage_people) manage.push({ key: 'people', routes: ['people'] })
  if (user.is_admin) {
    manage.push(
      { key: 'users', routes: ['users'] },
      { key: 'assets', routes: ['assets'] },
      { key: 'tokens', routes: ['tokens'] },
      { key: 'system', routes: ['system'] },
    )
  }
  return [
    { id: 'build' as const, items: build },
    { id: 'manage' as const, items: manage },
  ].filter((group) => group.items.length)
})

const isCurrent = (routes: string[]) => routes.includes(String(route.name))

function toggle(id: GroupId | 'person'): void {
  open.value = open.value === id ? null : id
}

function close(giveFocusBack = false): void {
  const was = open.value
  open.value = null
  if (giveFocusBack && was) {
    void nextTick(() => root.value?.querySelector<HTMLElement>(`[data-menu="${was}"]`)?.focus())
  }
}

/** Escape closes; the arrows go through the open menu's entries, from its button too. */
function onKeydown(event: KeyboardEvent, id: GroupId | 'person'): void {
  if (event.key === 'Escape' && open.value) {
    event.preventDefault()
    close(true)
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  if (open.value !== id) open.value = id
  void nextTick(() => {
    // Those shown: on a narrow screen, Help is in the person's menu, on a wide one beside it.
    const entries = [
      ...(root.value?.querySelectorAll<HTMLElement>(`#menu-${id} a, #menu-${id} button`) ?? []),
    ].filter((entry) => entry.checkVisibility?.() ?? true)
    if (!entries.length) return
    const at = entries.indexOf(document.activeElement as HTMLElement)
    const step = event.key === 'ArrowDown' ? 1 : -1
    const next = at < 0 ? (step > 0 ? 0 : entries.length - 1) : at + step
    entries[(next + entries.length) % entries.length]!.focus()
  })
}

function outside(event: PointerEvent): void {
  if (open.value && !root.value?.contains(event.target as Node)) close()
}

onMounted(() => document.addEventListener('pointerdown', outside))
onBeforeUnmount(() => document.removeEventListener('pointerdown', outside))
watch(
  () => route.fullPath,
  () => close(),
)

async function signOut(): Promise<void> {
  close()
  await session.logout()
  await router.push({ name: 'login' })
}
</script>

<template>
  <header ref="root" class="app-header">
    <RouterLink to="/" class="brand">{{ BRAND }}</RouterLink>
    <nav v-if="session.signedIn" :aria-label="t('nav.label')">
      <ul class="top">
        <li>
          <RouterLink
            :to="{ name: 'views' }"
            class="entry"
            :class="{ current: isCurrent(VIEW_ROUTES) }"
            :aria-current="isCurrent(VIEW_ROUTES) ? 'page' : undefined"
            >{{ t('nav.views') }}</RouterLink
          >
        </li>
        <li
          v-for="group of groups"
          :key="group.id"
          class="group"
          @keydown="onKeydown($event, group.id)"
        >
          <button
            type="button"
            class="entry"
            :class="{ current: group.items.some((item) => isCurrent(item.routes)) }"
            :data-menu="group.id"
            :aria-expanded="open === group.id"
            :aria-controls="`menu-${group.id}`"
            @click="toggle(group.id)"
          >
            {{ t(`nav.${group.id}`) }}<span class="caret" aria-hidden="true">▾</span>
          </button>
          <ul v-show="open === group.id" :id="`menu-${group.id}`" class="menu">
            <li v-for="item of group.items" :key="item.key">
              <RouterLink
                :to="{ name: item.routes[0] }"
                :aria-current="isCurrent(item.routes) ? 'page' : undefined"
              >
                <span class="name">{{ t(`nav.items.${item.key}.name`) }}</span>
                <span class="about">{{ t(`nav.items.${item.key}.about`) }}</span>
              </RouterLink>
            </li>
          </ul>
        </li>
      </ul>
    </nav>
    <span class="spacer" />
    <RouterLink
      v-if="session.user"
      :to="{ name: 'help' }"
      class="entry help-entry"
      :aria-current="route.name === 'help' ? 'page' : undefined"
      >{{ t('nav.help') }}</RouterLink
    >
    <div v-if="session.user" class="group" @keydown="onKeydown($event, 'person')">
      <button
        type="button"
        class="entry person"
        data-menu="person"
        :aria-expanded="open === 'person'"
        aria-controls="menu-person"
        :title="session.user.username"
        @click="toggle('person')"
      >
        {{ session.user.display_name }}<span class="caret" aria-hidden="true">▾</span>
      </button>
      <ul v-show="open === 'person'" id="menu-person" class="menu end">
        <li class="narrow-only">
          <RouterLink :to="{ name: 'help' }">
            <span class="name">{{ t('nav.help') }}</span>
          </RouterLink>
        </li>
        <li>
          <RouterLink :to="{ name: 'account' }">
            <span class="name">{{ t('nav.account') }}</span>
          </RouterLink>
        </li>
        <li>
          <button type="button" class="item" @click="signOut">
            <span class="name">{{ t('nav.signOut') }}</span>
          </button>
        </li>
      </ul>
    </div>
    <RouterLink v-else :to="{ name: 'login' }" class="entry">{{ t('nav.signIn') }}</RouterLink>
  </header>
</template>

<style scoped>
.app-header {
  position: relative;
  z-index: 20;
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 44px;
  padding: 0 16px;
  background: var(--fm-surface);
  border-bottom: 1px solid var(--fm-border);
  font-size: 14px;
}

.brand {
  font-weight: 700;
  color: var(--fm-fg);
  text-decoration: none;
}

ul {
  margin: 0;
  padding: 0;
  list-style: none;
}

.top {
  display: flex;
  align-items: center;
  gap: 4px;
}

.group {
  position: relative;
}

.entry {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-height: 32px;
  padding: 0 8px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--fm-muted);
  font: inherit;
  text-decoration: none;
  cursor: pointer;
}

.entry:hover,
.entry[aria-expanded='true'] {
  background: var(--fm-bg);
  color: var(--fm-fg);
}

.entry.current {
  color: var(--fm-fg);
  font-weight: 600;
}

.caret {
  font-size: 11px;
}

.menu {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  min-width: 300px;
  padding: 6px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  box-shadow: 0 6px 24px rgb(0 0 0 / 12%);
}

.menu.end {
  right: 0;
  left: auto;
  min-width: 180px;
}

.menu a,
.menu .item {
  display: flex;
  flex-direction: column;
  gap: 2px;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  border-radius: 6px;
  background: none;
  color: var(--fm-fg);
  font: inherit;
  text-align: left;
  text-decoration: none;
  cursor: pointer;
}

.menu a:hover,
.menu a:focus-visible,
.menu .item:hover,
.menu .item:focus-visible {
  background: var(--fm-bg);
}

.menu a[aria-current='page'] .name {
  font-weight: 600;
}

.about {
  color: var(--fm-muted);
  font-size: 13px;
}

.spacer {
  flex: 1;
}

.person {
  max-width: 220px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* Help beside the person's menu; on a narrow screen, in it (no room beside it at 320 px). */
.narrow-only {
  display: none;
}

@media (max-width: 480px) {
  .app-header {
    gap: 4px;
    padding: 0 8px;
  }

  .help-entry {
    display: none;
  }

  .narrow-only {
    display: list-item;
  }

  .brand {
    display: none;
  }

  .menu {
    position: fixed;
    top: 48px;
    right: 8px;
    left: 8px;
    min-width: 0;
  }

  .entry {
    padding: 0 5px;
  }

  .person {
    max-width: 96px;
  }
}
</style>
