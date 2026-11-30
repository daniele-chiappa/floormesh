import {
  createRouter,
  createWebHistory,
  type RouteLocationNormalized,
  type RouteLocationRaw,
} from 'vue-router'

import type { CurrentUser } from '@floormesh/contracts'

import { setPageTitle, type TitleKey } from '@/lib/page-title'
import HomePage from '@/pages/HomePage.vue'
import LoginPage from '@/pages/LoginPage.vue'
import NotFoundPage from '@/pages/NotFoundPage.vue'
import { useSession } from '@/stores/session'

declare module 'vue-router' {
  interface RouteMeta {
    /** Only for signed-in users; others are sent to the sign-in page. */
    requiresAuth?: boolean
    /** No application header (share links, embeds). */
    bare?: boolean
  }
}

// Route components live in src/pages (not src/views) so that "view" keeps its
// domain meaning: a saved, server-enforced configuration over maps. The map
// pages are loaded on demand: they bring the scene engine and Three.js.
const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', name: 'home', component: HomePage },
    { path: '/login', name: 'login', component: LoginPage },
    {
      path: '/account',
      name: 'account',
      component: () => import('@/pages/AccountPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/v/:viewId',
      name: 'view',
      component: () => import('@/pages/ViewPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      // A baseline's report, to print (ADR-0048).
      path: '/v/:viewId/baselines/:baseline',
      name: 'baseline-report',
      component: () => import('@/pages/BaselineReportPage.vue'),
      meta: { requiresAuth: true, bare: true },
    },
    {
      // An OEE report, to print (ADR-0055).
      path: '/v/:viewId/oee',
      name: 'oee-report',
      component: () => import('@/pages/OeeReportPage.vue'),
      meta: { requiresAuth: true, bare: true },
    },
    {
      path: '/maps',
      name: 'maps',
      component: () => import('@/pages/MapsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/maps/new',
      name: 'map-new',
      component: () => import('@/pages/NewMapPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/maps/:slug',
      name: 'map',
      component: () => import('@/pages/MapPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/maps/:slug/import',
      name: 'map-import',
      component: () => import('@/pages/MapImportPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/maps/:slug/edit/:floor',
      name: 'map-edit',
      component: () => import('@/pages/MapEditorPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/widgets',
      name: 'widgets',
      component: () => import('@/pages/WidgetsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/widgets/:id/edit',
      name: 'widget-edit',
      component: () => import('@/pages/WidgetEditorPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/alarms',
      name: 'alarms',
      component: () => import('@/pages/AlarmsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/connectors',
      name: 'connectors',
      component: () => import('@/pages/ConnectorsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/integrations',
      name: 'integrations',
      component: () => import('@/pages/IntegrationsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/people',
      name: 'people',
      component: () => import('@/pages/PeoplePage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/system',
      name: 'system',
      component: () => import('@/pages/SystemPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/admin/users',
      name: 'users',
      component: () => import('@/pages/AdminUsersPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/assets',
      name: 'assets',
      component: () => import('@/pages/AssetsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/tokens',
      name: 'tokens',
      component: () => import('@/pages/TokensPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/views',
      name: 'views',
      component: () => import('@/pages/ViewsPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/views/new',
      name: 'view-new',
      component: () => import('@/pages/ViewEditorPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/views/:slug/edit',
      name: 'view-edit',
      component: () => import('@/pages/ViewEditorPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      // FloorMesh's guides, as the instance serves them: `/help/views#share-links`.
      path: '/help/:guide*',
      name: 'help',
      component: () => import('@/pages/HelpPage.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/s/:token',
      name: 'share',
      component: () => import('@/pages/SharePage.vue'),
      meta: { bare: true },
    },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: NotFoundPage },
  ],
})

/**
 * Where a navigation may go: signed out, to the sign-in page first; with a password
 * someone else chose (the server refuses the rest anyway), to the account page first.
 */
export function destination(
  to: RouteLocationNormalized,
  user: CurrentUser | null,
): true | RouteLocationRaw {
  // Framed in a host page, a view signs in with the host's token instead (ADR-0035).
  const embedded = to.name === 'view' && to.query.embed === '1'
  if (to.meta.requiresAuth && !user && !embedded) {
    return { name: 'login', query: { next: to.fullPath } }
  }
  if (user?.password_change_required && to.name !== 'account' && to.name !== 'login') {
    return { name: 'account', query: { next: to.fullPath } }
  }
  return true
}

/** What each route shows, for the browser tab's title (WCAG 2.4.2). */
const TITLES: Record<string, TitleKey> = {
  home: 'home',
  login: 'login',
  account: 'account',
  views: 'views',
  view: 'view',
  'view-new': 'viewNew',
  'view-edit': 'viewEdit',
  'oee-report': 'oeeReport',
  'baseline-report': 'baselineReport',
  maps: 'maps',
  'map-new': 'mapNew',
  map: 'map',
  'map-import': 'mapImport',
  'map-edit': 'mapEdit',
  widgets: 'widgets',
  'widget-edit': 'widgetEdit',
  alarms: 'alarms',
  connectors: 'connectors',
  integrations: 'integrations',
  people: 'people',
  users: 'users',
  assets: 'assets',
  tokens: 'tokens',
  system: 'system',
  share: 'share',
  help: 'help',
  'not-found': 'notFound',
}

router.afterEach((to) => setPageTitle(TITLES[String(to.name)] ?? null))

router.beforeEach(async (to) => {
  if (to.meta.bare && !to.meta.requiresAuth) return true // share links never need a session
  const session = useSession()
  await session.load()
  return destination(to, session.user)
})

export default router
