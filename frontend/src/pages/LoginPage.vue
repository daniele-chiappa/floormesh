<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import { ApiError } from '@/api/http'
import type { IdentityProvider } from '@floormesh/contracts'
import { currentLocale, isLocale, LOCALES, setLocale } from '@/i18n'
import { useSession } from '@/stores/session'

/** Why a sign-in at an identity provider came back here (`?sso_error=`, ADR 0030). */
const SSO_ERRORS = ['failed', 'cancelled', 'inactive', 'unavailable'] as const
type SsoError = (typeof SSO_ERRORS)[number]

const { t } = useI18n()
const session = useSession()
const route = useRoute()
const router = useRouter()
const identifier = ref('')
const password = ref('')
const busy = ref(false)
const next = computed(() =>
  typeof route.query.next === 'string' && route.query.next.startsWith('/') ? route.query.next : '/',
)
const reason = route.query.sso_error
const sso = ref<SsoError | null>(
  typeof reason === 'string'
    ? (SSO_ERRORS as readonly string[]).includes(reason)
      ? (reason as SsoError)
      : 'failed'
    : null,
)
const error = ref<string | null>(null)
/** The message to show: the form's, or why the identity provider sent the person back. */
const shown = computed(() => error.value ?? (sso.value ? t(`login.sso.${sso.value}`) : null))
const identityProviders = computed(() => session.config?.identity_providers ?? [])
/** Issuers whose accounts sign in on this form too (ADR 0034). */
const delegates = computed(() => session.config?.password_delegates ?? [])
const passwordSignIn = computed(
  () => (session.config?.providers.includes('local') ?? true) || delegates.value.length > 0,
)
/** Everyone else signs in through an identity provider: the form is tucked away, unless
 * an issuer's accounts sign in on it. */
const adminsOnly = computed(() => session.config?.local_sign_in === 'administrators')
const formOpened = ref(false)
const showForm = computed(
  () =>
    passwordSignIn.value && (delegates.value.length > 0 || !adminsOnly.value || formOpened.value),
)
const accounts = computed(() =>
  delegates.value.map((delegate) => delegate.label).join(` ${t('login.or')} `),
)
/** The language of the interface, kept in this browser until someone signs in (ADR-0074). */
const language = computed({
  get: () => currentLocale(),
  set: (chosen: string) => {
    if (isLocale(chosen)) setLocale(chosen)
  },
})

function startUrl(provider: IdentityProvider): string {
  const query = next.value === '/' ? '' : `?next=${encodeURIComponent(next.value)}`
  return `/api/auth/oidc/${encodeURIComponent(provider.name)}/start${query}`
}

async function submit(): Promise<void> {
  busy.value = true
  error.value = null
  sso.value = null
  try {
    await session.login(identifier.value, password.value)
    await router.replace(next.value)
  } catch (failure) {
    error.value = failure instanceof ApiError ? failure.message : t('login.failed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="login">
    <form @submit.prevent="submit">
      <h1>{{ t('login.title') }}</h1>
      <a
        v-for="provider of identityProviders"
        :key="provider.name"
        class="provider"
        :href="startUrl(provider)"
        >{{ t('login.withProvider', { provider: provider.label }) }}</a
      >
      <button
        v-if="passwordSignIn && adminsOnly && !formOpened && !delegates.length"
        type="button"
        class="link"
        @click="formOpened = true"
      >
        {{ t('login.adminsWithPassword') }}
      </button>
      <p v-else-if="identityProviders.length && showForm" class="or">
        {{ t('login.orWithPassword') }}
      </p>
      <p v-if="showForm && delegates.length" class="accounts">
        {{ t(adminsOnly ? 'login.withAccounts' : 'login.withAccountsOrOwn', { accounts }) }}
      </p>
      <template v-if="showForm">
        <label>
          {{ session.loginLabel }}
          <input
            v-model="identifier"
            name="identifier"
            :type="session.config?.login_field === 'email' ? 'email' : 'text'"
            autocomplete="username"
            required
          />
        </label>
        <label>
          {{ t('login.password') }}
          <input
            v-model="password"
            name="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </label>
      </template>
      <p v-if="shown" class="error" role="alert">{{ shown }}</p>
      <button v-if="showForm" type="submit" :disabled="busy">{{ t('login.submit') }}</button>
      <label class="language">
        {{ t('language.label') }}
        <select v-model="language" name="locale">
          <option v-for="code of LOCALES" :key="code" :value="code" :lang="code">
            {{ t(`language.names.${code}`) }}
          </option>
        </select>
      </label>
    </form>
  </main>
</template>

<style scoped>
.login {
  display: grid;
  place-items: center;
  min-height: calc(100vh - 45px);
}

form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 300px;
  padding: 24px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
}

h1 {
  margin: 0 0 4px;
  font-size: 20px;
}

label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 13px;
  color: var(--fm-muted);
}

input {
  padding: 6px 8px;
  font: inherit;
}

.error {
  margin: 0;
  color: var(--fm-error);
  font-size: 13px;
}

.provider {
  padding: 8px 10px;
  border: 1px solid var(--fm-accent);
  border-radius: 6px;
  color: var(--fm-fg);
  text-align: center;
  text-decoration: none;
}

.provider:hover {
  background: var(--fm-bg);
}

.link {
  align-self: center;
  padding: 0;
  border: 0;
  background: none;
  color: var(--fm-muted);
  font: inherit;
  font-size: 13px;
  text-decoration: underline;
  cursor: pointer;
}

.language {
  margin-top: 8px;
  font-size: 13px;
}

.or,
.accounts {
  margin: 4px 0 0;
  color: var(--fm-muted);
  font-size: 13px;
  text-align: center;
}
</style>
