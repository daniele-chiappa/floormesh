<script setup lang="ts">
/**
 * Users and teams (ADR-0007), for instance administrators: who may see and do what. A
 * team gives its members an access level on every map and view or on selected ones, and
 * permissions. People who sign in through an identity provider, or with an issuer's
 * tokens, get some teams from their groups (ADR-0030, ADR-0034): those mappings are the
 * configuration's, shown read-only.
 *
 * A team's maps and views are found by name or id, in two groups, those it has first
 * (iteration 27); the page reflows at 320 px and at 200% (WCAG 1.4.10).
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import { ApiError } from '@/api/http'
import { listMaps } from '@/api/maps'
import {
  addMember,
  addResource,
  createTeam,
  createUser,
  deleteTeam,
  listIdentitySources,
  listTeams,
  listUsers,
  removeMember,
  removeResource,
  resetPassword,
  updateTeam,
  updateUser,
} from '@/api/users'
import { listViews } from '@/api/views'
import type {
  IdentitySourceInfo,
  MapInfo,
  Permission,
  ResourceRef,
  TeamInfo,
  UserInfo,
  ViewInfo,
} from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import { PERMISSIONS } from '@/lib/permissions'
import { useSession } from '@/stores/session'
import { formatDateTime } from '@/lib/format'

type AccessLevel = TeamInfo['access']
const ACCESS: AccessLevel[] = ['read', 'write', 'admin']

/** The settings that map groups to teams (environment variables, never translated). */
const OIDC_SETTING = 'FLOORMESH_OIDC_PROVIDERS'
const JWT_SETTING = 'FLOORMESH_JWT_ISSUERS'

const { t } = useI18n()
const session = useSession()
const users = ref<UserInfo[]>([])
const teams = ref<TeamInfo[]>([])
const sources = ref<IdentitySourceInfo[]>([])
const maps = ref<MapInfo[]>([])
const views = ref<ViewInfo[]>([])
const error = ref<string | null>(null)
const busy = ref(false)
/** The member picked to add, per team. */
const adding = reactive<Record<string, string>>({})

const isAdmin = computed(() => session.user?.is_admin ?? false)
const people = computed(() => users.value.filter((u) => !u.is_service))
const titles = computed(() => {
  const found = new Map<string, string>()
  for (const v of views.value)
    found.set(`view:${v.id}`, t('usersPage.teams.view', { title: v.title }))
  for (const m of maps.value) found.set(`map:${m.id}`, t('usersPage.teams.map', { title: m.title }))
  return found
})
/** Team name → the groups (and their source) that make its members. */
const synced = computed(() => {
  const found = new Map<string, string[]>()
  for (const source of sources.value) {
    for (const [group, names] of Object.entries(source.group_teams)) {
      for (const name of names ?? [])
        found.set(name, [...(found.get(name) ?? []), `${source.name}: ${group}`])
    }
  }
  return found
})

function message(failure: unknown): string {
  return failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
}

async function refresh(): Promise<void> {
  const [u, t, s, m, v] = await Promise.all([
    listUsers(),
    listTeams(),
    listIdentitySources(),
    listMaps(),
    listViews(),
  ])
  users.value = u
  teams.value = t
  for (const team of t) adding[team.id] ??= ''
  sources.value = s
  maps.value = m
  views.value = v
}

async function act(action: () => Promise<unknown>): Promise<void> {
  busy.value = true
  error.value = null
  try {
    await action()
    await refresh()
  } catch (failure) {
    error.value = message(failure)
  } finally {
    busy.value = false
  }
}

function signsInWith(user: UserInfo): string {
  const password = user.has_password ? [t('usersPage.users.password')] : []
  return [...password, ...user.identity_providers].join(', ') || '—'
}

function day(iso: string | null): string {
  return iso
    ? formatDateTime(iso, { dateStyle: 'short', timeStyle: 'short' })
    : t('usersPage.users.never')
}

function scope(team: TeamInfo): string {
  if (team.includes_all) return t('usersPage.teams.every')
  const names = team.resources.map(
    (r) => titles.value.get(`${r.type}:${r.id}`) ?? t(`usersPage.teams.${r.type}Gone`),
  )
  return names.join(', ') || t('usersPage.teams.nothing')
}

function accessName(level: AccessLevel): string {
  return t(`usersPage.teams.levels.${level}`)
}

// --- users ------------------------------------------------------------------------------

const newUser = reactive({
  username: '',
  display_name: '',
  email: '',
  password: '',
  is_admin: false,
})

function addUser(): Promise<void> {
  return act(async () => {
    await createUser({
      username: newUser.username,
      display_name: newUser.display_name || null,
      email: newUser.email || null,
      password: newUser.password || null,
      is_admin: newUser.is_admin,
    })
    Object.assign(newUser, {
      username: '',
      display_name: '',
      email: '',
      password: '',
      is_admin: false,
    })
  })
}

function setPassword(user: UserInfo): Promise<void> | undefined {
  const password = window.prompt(t('usersPage.users.newPassword', { user: user.username }))
  if (!password) return
  return act(() => resetPassword(user.id, password))
}

// --- teams ------------------------------------------------------------------------------

const newTeam = reactive({ name: '', access: 'read' as AccessLevel, includes_all: false })
const editing = ref<string | null>(null)
const draft = reactive({
  name: '',
  description: '',
  access: 'read' as AccessLevel,
  includes_all: false,
  permissions: [] as Permission[],
  resources: [] as string[], // `map:<id>` / `view:<id>`
})

function addTeam(): Promise<void> {
  return act(async () => {
    await createTeam({ ...newTeam })
    Object.assign(newTeam, { name: '', access: 'read', includes_all: false })
  })
}

/** The search among maps and views of the team being edited. */
const search = ref('')

interface Choice {
  key: string
  title: string
  id: string
}

/** Maps or views matching the search, those the team has first, then by title. */
function choices(kind: 'map' | 'view'): Choice[] {
  const words = search.value.trim().toLowerCase()
  const listed =
    kind === 'map'
      ? maps.value.map((m) => ({ key: `map:${m.id}`, title: m.title, id: m.slug }))
      : views.value.map((v) => ({ key: `view:${v.id}`, title: v.title, id: v.slug }))
  const chosen = new Set(draft.resources)
  return listed
    .filter((c) => !words || `${c.title} ${c.id}`.toLowerCase().includes(words))
    .sort(
      (a, b) =>
        Number(chosen.has(b.key)) - Number(chosen.has(a.key)) || a.title.localeCompare(b.title),
    )
}

/** How many of a kind the team has, of how many. */
function chosenOf(kind: 'map' | 'view'): string {
  const total = kind === 'map' ? maps.value.length : views.value.length
  const n = draft.resources.filter((key) => key.startsWith(`${kind}:`)).length
  return t('usersPage.teams.chosen', { n, total })
}

function edit(team: TeamInfo): void {
  editing.value = team.id
  search.value = ''
  Object.assign(draft, {
    name: team.name,
    description: team.description ?? '',
    access: team.access,
    includes_all: team.includes_all,
    permissions: [...team.permissions] as Permission[],
    resources: team.resources.map((r) => `${r.type}:${r.id}`),
  })
}

function resource(key: string): ResourceRef {
  const [type, id] = key.split(':') as ['map' | 'view', string]
  return { type, id }
}

function save(team: TeamInfo): Promise<void> {
  return act(async () => {
    await updateTeam(team.id, {
      name: draft.name,
      description: draft.description || null,
      access: draft.access,
      includes_all: draft.includes_all,
      permissions: draft.permissions,
    })
    const before = new Set(team.resources.map((r) => `${r.type}:${r.id}`))
    const after = new Set(draft.includes_all ? [] : draft.resources)
    for (const key of after) if (!before.has(key)) await addResource(team.id, resource(key))
    for (const key of before) if (!after.has(key)) await removeResource(team.id, resource(key))
    editing.value = null
  })
}

function remove(team: TeamInfo): Promise<void> | undefined {
  if (!window.confirm(t('usersPage.teams.deleteConfirm', { name: team.name }))) return
  return act(() => deleteTeam(team.id))
}

function join(team: TeamInfo): Promise<void> | undefined {
  const userId = adding[team.id]
  if (!userId) return
  return act(async () => {
    await addMember(team.id, userId)
    adding[team.id] = ''
  })
}

/** A team a group makes, said missing when there is no such team. */
function groupTeam(source: IdentitySourceInfo, name: string): string {
  return source.missing_teams.includes(name) ? `${name} ${t('usersPage.groups.noSuchTeam')}` : name
}

function groupsOf(team: TeamInfo): string {
  return (synced.value.get(team.name) ?? []).join(', ')
}

function candidates(team: TeamInfo): UserInfo[] {
  const members = new Set(team.members.map((m) => m.id))
  return people.value.filter((u) => !members.has(u.id))
}

onMounted(async () => {
  if (!isAdmin.value) return
  try {
    await refresh()
  } catch (failure) {
    error.value = message(failure)
  }
})
</script>

<template>
  <main class="page users-page">
    <div class="section-head">
      <h1>{{ t('usersPage.title') }}</h1>
      <HelpLink
        guide="architecture"
        section="authentication-and-access"
        :topic="t('usersPage.title')"
      />
    </div>
    <p v-if="!isAdmin" class="card muted">{{ t('usersPage.adminsOnly') }}</p>
    <template v-else>
      <p v-if="error" class="error" role="alert">{{ error }}</p>

      <section class="card" aria-labelledby="users-title">
        <h2 id="users-title">{{ t('usersPage.users.title') }}</h2>
        <table class="list-table users">
          <thead>
            <tr>
              <th>{{ t('usersPage.users.user') }}</th>
              <th>{{ t('usersPage.users.signsIn') }}</th>
              <th>{{ t('usersPage.users.teams') }}</th>
              <th>{{ t('usersPage.users.lastSignIn') }}</th>
              <th>
                <span class="visually-hidden">{{ t('usersPage.users.actions') }}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="u in people"
              :key="u.id"
              :class="{ inactive: !u.is_active }"
              :data-user="u.username"
            >
              <td :data-label="t('usersPage.users.user')">
                {{ u.display_name || u.username }}
                <span class="muted"
                  >· {{ u.username }}<template v-if="u.email"> · {{ u.email }}</template></span
                >
                <span v-if="u.is_admin" class="badge">{{
                  t('usersPage.users.administrator')
                }}</span>
                <span v-if="!u.is_active" class="badge">{{
                  t('usersPage.users.deactivated')
                }}</span>
              </td>
              <td :data-label="t('usersPage.users.signsIn')">{{ signsInWith(u) }}</td>
              <td :data-label="t('usersPage.users.teams')">
                {{ u.teams.map((team) => team.name).join(', ') || '—' }}
              </td>
              <td :data-label="t('usersPage.users.lastSignIn')">{{ day(u.last_login_at) }}</td>
              <td>
                <div class="row-actions">
                  <button
                    type="button"
                    :disabled="busy"
                    @click="act(() => updateUser(u.id, { is_admin: !u.is_admin }))"
                  >
                    {{
                      u.is_admin ? t('usersPage.users.removeAdmin') : t('usersPage.users.makeAdmin')
                    }}
                  </button>
                  <button
                    type="button"
                    :disabled="busy || u.id === session.user?.id"
                    :class="{ danger: u.is_active }"
                    @click="act(() => updateUser(u.id, { is_active: !u.is_active }))"
                  >
                    {{
                      u.is_active ? t('usersPage.users.deactivate') : t('usersPage.users.activate')
                    }}
                  </button>
                  <button
                    v-if="u.has_password"
                    type="button"
                    :disabled="busy"
                    @click="setPassword(u)"
                  >
                    {{ t('usersPage.users.setPassword') }}
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        <form class="new" @submit.prevent="addUser">
          <h3>{{ t('usersPage.newUser.title') }}</h3>
          <div class="fields">
            <label
              >{{ t('usersPage.newUser.username') }}
              <input v-model="newUser.username" name="user-username" required maxlength="60"
            /></label>
            <label
              >{{ t('usersPage.newUser.name') }}
              <input v-model="newUser.display_name" name="user-name" maxlength="100"
            /></label>
            <label
              >{{ t('usersPage.newUser.email') }}
              <input v-model="newUser.email" name="user-email" type="email"
            /></label>
            <label>
              {{ t('usersPage.newUser.password') }}
              <input
                v-model="newUser.password"
                name="user-password"
                type="password"
                autocomplete="new-password"
              />
            </label>
            <label class="check"
              ><input v-model="newUser.is_admin" type="checkbox" />
              {{ t('usersPage.users.administrator') }}</label
            >
          </div>
          <p class="muted">{{ t('usersPage.newUser.noPassword') }}</p>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">
              {{ t('usersPage.newUser.create') }}
            </button>
          </div>
        </form>
      </section>

      <section class="card" aria-labelledby="teams-title">
        <h2 id="teams-title">{{ t('usersPage.teams.title') }}</h2>
        <article v-for="team in teams" :key="team.id" class="team" :data-team="team.name">
          <template v-if="editing !== team.id">
            <header>
              <h3>{{ team.name }}</h3>
              <span class="muted">{{
                t('usersPage.teams.scope', { access: accessName(team.access), scope: scope(team) })
              }}</span>
              <span class="spacer" />
              <button type="button" :disabled="busy" @click="edit(team)">
                {{ t('usersPage.teams.edit') }}
              </button>
              <button type="button" class="danger" :disabled="busy" @click="remove(team)">
                {{ t('usersPage.teams.delete') }}
              </button>
            </header>
            <p v-if="team.description" class="muted">{{ team.description }}</p>
            <p v-if="team.permissions.length" class="permissions">
              <code v-for="p of team.permissions" :key="p" :title="PERMISSIONS[p as Permission]">{{
                p
              }}</code>
            </p>
            <p v-if="groupsOf(team)" class="muted synced">
              {{ t('usersPage.teams.synced', { groups: groupsOf(team) }) }}
            </p>
            <ul class="members">
              <li v-for="m of team.members" :key="m.id">
                {{ m.display_name || m.username }}
                <button
                  type="button"
                  class="link"
                  :aria-label="
                    t('usersPage.teams.removeMember', { user: m.username, team: team.name })
                  "
                  :disabled="busy"
                  @click="act(() => removeMember(team.id, m.id))"
                >
                  ×
                </button>
              </li>
              <li v-if="!team.members.length" class="muted">
                {{ t('usersPage.teams.noMembers') }}
              </li>
            </ul>
            <form class="add-member" @submit.prevent="join(team)">
              <select
                v-model="adding[team.id]"
                :name="`member-${team.name}`"
                :aria-label="t('usersPage.teams.addMember')"
              >
                <option value="">{{ t('usersPage.teams.addMemberChoice') }}</option>
                <option v-for="u of candidates(team)" :key="u.id" :value="u.id">
                  {{ u.username }}
                </option>
              </select>
              <button type="submit" :disabled="busy || !adding[team.id]">
                {{ t('usersPage.teams.add') }}
              </button>
            </form>
          </template>
          <form v-else class="edit" @submit.prevent="save(team)">
            <div class="fields">
              <label
                >{{ t('usersPage.teams.name') }}
                <input v-model="draft.name" name="team-name" required maxlength="100"
              /></label>
              <label
                >{{ t('usersPage.teams.description') }}
                <input v-model="draft.description" name="team-description"
              /></label>
              <label>
                {{ t('usersPage.teams.access') }}
                <select v-model="draft.access" name="team-access">
                  <option v-for="a of ACCESS" :key="a" :value="a">{{ accessName(a) }}</option>
                </select>
              </label>
            </div>
            <fieldset>
              <legend>{{ t('usersPage.teams.on') }}</legend>
              <label class="check"
                ><input v-model="draft.includes_all" type="checkbox" name="team-all" />
                {{ t('usersPage.teams.every') }}</label
              >
              <template v-if="!draft.includes_all">
                <label class="search">
                  {{ t('usersPage.teams.search') }}
                  <input
                    v-model="search"
                    type="search"
                    name="team-resources-search"
                    :placeholder="t('usersPage.teams.searchHint')"
                  />
                </label>
                <fieldset
                  v-for="kind of ['map', 'view'] as const"
                  :key="kind"
                  class="resources"
                  :data-resources="kind"
                >
                  <legend>
                    {{ kind === 'map' ? t('usersPage.teams.maps') : t('usersPage.teams.views') }}
                    <span class="muted">{{ chosenOf(kind) }}</span>
                  </legend>
                  <label v-for="c of choices(kind)" :key="c.key" class="check">
                    <input v-model="draft.resources" type="checkbox" :value="c.key" />
                    {{ c.title }} <code class="key">{{ c.id }}</code>
                  </label>
                  <p v-if="!choices(kind).length" class="muted">
                    {{ t('usersPage.teams.noneFound') }}
                  </p>
                </fieldset>
              </template>
            </fieldset>
            <fieldset>
              <legend>{{ t('usersPage.teams.permissions') }}</legend>
              <label v-for="(what, p) of PERMISSIONS" :key="p" class="check permission">
                <input v-model="draft.permissions" type="checkbox" :value="p" />
                <span
                  ><code>{{ p }}</code> <span class="muted">· {{ what }}</span></span
                >
              </label>
            </fieldset>
            <div class="actions">
              <button type="submit" class="primary" :disabled="busy">
                {{ t('usersPage.teams.save') }}
              </button>
              <button type="button" :disabled="busy" @click="editing = null">
                {{ t('usersPage.teams.cancel') }}
              </button>
            </div>
          </form>
        </article>
        <form class="new" @submit.prevent="addTeam">
          <h3>{{ t('usersPage.teams.newTeam') }}</h3>
          <div class="fields">
            <label
              >{{ t('usersPage.teams.name') }}
              <input v-model="newTeam.name" name="new-team-name" required maxlength="100"
            /></label>
            <label>
              {{ t('usersPage.teams.access') }}
              <select v-model="newTeam.access" name="new-team-access">
                <option v-for="a of ACCESS" :key="a" :value="a">{{ accessName(a) }}</option>
              </select>
            </label>
            <label class="check"
              ><input v-model="newTeam.includes_all" type="checkbox" />
              {{ t('usersPage.teams.every') }}</label
            >
          </div>
          <div class="actions">
            <button type="submit" class="primary" :disabled="busy">
              {{ t('usersPage.teams.createTeam') }}
            </button>
          </div>
        </form>
      </section>

      <section v-if="sources.length" class="card" aria-labelledby="groups-title">
        <h2 id="groups-title">{{ t('usersPage.groups.title') }}</h2>
        <i18n-t keypath="usersPage.groups.about" tag="p" class="muted" scope="global">
          <template #oidc
            ><code>{{ OIDC_SETTING }}</code></template
          >
          <template #jwt
            ><code>{{ JWT_SETTING }}</code></template
          >
        </i18n-t>
        <article v-for="s of sources" :key="s.name" class="source" :data-source="s.name">
          <h3>
            {{ s.name }}
            <span class="muted"
              >·
              {{
                s.kind === 'oidc'
                  ? t('usersPage.groups.identityProvider')
                  : t('usersPage.groups.tokenIssuer')
              }}<template v-if="s.label"> · {{ s.label }}</template> ·
              {{ t('usersPage.groups.claim') }} <code>{{ s.groups_claim }}</code></span
            >
          </h3>
          <div class="scroll">
            <table class="list-table">
              <tbody>
                <tr v-for="(names, group) of s.group_teams" :key="group">
                  <td>
                    <code>{{ group }}</code>
                  </td>
                  <td>
                    <span
                      v-for="n of names"
                      :key="n"
                      :class="{ missing: s.missing_teams.includes(n) }"
                    >
                      {{ groupTeam(s, n) }}
                    </span>
                  </td>
                </tr>
                <tr v-if="s.admin_groups.length">
                  <td>
                    <code>{{ s.admin_groups.join(', ') }}</code>
                  </td>
                  <td>{{ t('usersPage.groups.administrators') }}</td>
                </tr>
                <tr v-if="!Object.keys(s.group_teams).length && !s.admin_groups.length">
                  <td colspan="2" class="muted">{{ t('usersPage.groups.none') }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </article>
      </section>
    </template>
  </main>
</template>

<style scoped>
.users-page {
  overflow-wrap: anywhere;
}

.row-actions {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
}

/* Targets of 24 px at least (WCAG 2.5.8). */
.row-actions button,
.team header button,
.add-member button,
.add-member select {
  min-height: 24px;
  padding: 2px 8px;
  font-size: 0.8rem;
}

.fields {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(14rem, 100%), 1fr));
  gap: 0.5rem 1rem;
}

.fields input,
.fields select,
.search input {
  box-sizing: border-box;
  max-width: 100%;
}

.search {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
}

.resources {
  max-height: 18rem;
  overflow-y: auto;
}

.resources .key {
  margin-left: 0.3rem;
  font-size: 0.75rem;
  color: var(--fm-muted);
}

.check.permission {
  align-items: flex-start;
}

.scroll {
  overflow-x: auto;
}

/* At 320 px, or at 200%: one user a block, each cell named (WCAG 1.4.10). */
@media (max-width: 48rem) {
  .users thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0 0 0 0);
  }

  .users tr,
  .users td {
    display: block;
  }

  .users tr {
    padding: 0.4rem 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .users td {
    border: 0;
    padding: 0.1rem 0;
  }

  .users td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
    font-size: 0.8rem;
  }

  .row-actions {
    justify-content: flex-start;
  }

  .team header {
    flex-wrap: wrap;
  }

  .team header .spacer {
    display: none;
  }

  .add-member {
    flex-wrap: wrap;
  }

  .add-member select {
    max-width: 100%;
  }
}

tr.inactive td {
  color: var(--fm-muted);
}

.badge {
  margin-left: 6px;
  padding: 0 6px;
  border: 1px solid var(--fm-border);
  border-radius: 8px;
  font-size: 0.75rem;
}

.new,
.team,
.source {
  margin-top: 1rem;
  padding-top: 0.75rem;
  border-top: 1px solid var(--fm-border);
}

.team header {
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.team h3,
.new h3,
.source h3 {
  margin: 0;
  font-size: 1rem;
}

.spacer {
  flex: 1;
}

.permissions {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}

.members {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin: 0.5rem 0;
  padding: 0;
  list-style: none;
}

.add-member {
  display: flex;
  gap: 6px;
}

.members button {
  min-width: 24px;
  min-height: 24px;
  padding: 0 4px;
  border: none;
  background: none;
  color: var(--fm-muted);
}

fieldset {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0.75rem 0 0;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--fm-border);
  border-radius: 6px;
  font-size: 0.9rem;
}

.check {
  flex-direction: row;
  align-items: center;
  gap: 6px;
}

.missing {
  color: var(--fm-danger, #e24b4a);
}
</style>
