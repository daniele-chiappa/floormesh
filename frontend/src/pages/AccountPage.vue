<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'

import { changePassword, chooseLocale } from '@/api/auth'
import { ApiError } from '@/api/http'
import { browserLocale, forgetLocale, isLocale, LOCALES, setLocale } from '@/i18n'
import { useSession } from '@/stores/session'

const MIN_LENGTH = 8 // as the server's policy (floormesh.auth.passwords)

const { t } = useI18n()
const session = useSession()
const route = useRoute()
const router = useRouter()
const current = ref('')
const next = ref('')
const again = ref('')
const error = ref<string | null>(null)
const done = ref(false)
const busy = ref(false)
/** Signed in with a password someone else chose: nothing else until it is changed. */
const required = computed(() => session.user?.password_change_required ?? false)
/** Users of an identity provider have no password here to change (ADR 0030). */
const hasPassword = computed(() => session.user?.has_password ?? true)

/** The language chosen, `''` for the browser's (ADR-0074). */
const language = ref(isLocale(session.user?.locale) ? session.user.locale : '')
const languageSaved = ref(false)
const languageError = ref<string | null>(null)

async function saveLanguage(): Promise<void> {
  languageSaved.value = false
  languageError.value = null
  const chosen = isLocale(language.value) ? language.value : null
  try {
    await chooseLocale(chosen)
    if (chosen) setLocale(chosen)
    else forgetLocale()
    await session.reload()
    languageSaved.value = true
  } catch (failure) {
    languageError.value =
      failure instanceof ApiError ? failure.message : t('account.language.notSaved')
  }
}

async function submit(): Promise<void> {
  error.value = null
  done.value = false
  if (next.value !== again.value) {
    error.value = t('account.password.differ')
    return
  }
  busy.value = true
  try {
    await changePassword(current.value, next.value)
    await session.reload()
    done.value = true
    current.value = next.value = again.value = ''
    const target = route.query.next
    if (typeof target === 'string' && target.startsWith('/')) await router.replace(target)
  } catch (failure) {
    error.value = failure instanceof ApiError ? failure.message : t('account.password.notChanged')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="account">
    <h1>{{ t('account.title') }}</h1>
    <form v-if="hasPassword && required" class="card" @submit.prevent="submit">
      <h2>{{ t('account.password.title') }}</h2>
      <p class="notice" role="status">{{ t('account.password.required') }}</p>
      <label>
        {{ t('account.password.current') }}
        <input
          v-model="current"
          name="current-password"
          type="password"
          autocomplete="current-password"
          required
        />
      </label>
      <label>
        {{ t('account.password.new') }}
        <input
          v-model="next"
          name="new-password"
          type="password"
          autocomplete="new-password"
          :minlength="MIN_LENGTH"
          required
        />
      </label>
      <label>
        {{ t('account.password.again') }}
        <input
          v-model="again"
          name="new-password-again"
          type="password"
          autocomplete="new-password"
          :minlength="MIN_LENGTH"
          required
        />
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <button type="submit" :disabled="busy">{{ t('account.password.submit') }}</button>
    </form>
    <template v-else>
      <section class="card">
        <h2 id="language-title">{{ t('account.language.title') }}</h2>
        <select
          v-model="language"
          name="locale"
          aria-labelledby="language-title"
          @change="saveLanguage"
        >
          <option value="">
            {{
              t('account.language.browser', {
                language: t(`language.names.${browserLocale()}`),
              })
            }}
          </option>
          <option v-for="code of LOCALES" :key="code" :value="code" :lang="code">
            {{ t(`language.names.${code}`) }}
          </option>
        </select>
        <p class="hint">{{ t('account.language.hint') }}</p>
        <p v-if="languageError" class="error" role="alert">{{ languageError }}</p>
        <p v-if="languageSaved" class="done" role="status">{{ t('account.language.saved') }}</p>
      </section>
      <section v-if="!hasPassword" class="card">
        <h2>{{ t('account.password.title') }}</h2>
        <p class="hint">{{ t('account.identityProvider') }}</p>
      </section>
      <form v-else class="card" @submit.prevent="submit">
        <h2>{{ t('account.password.title') }}</h2>
        <p class="hint">{{ t('account.password.hint') }}</p>
        <label>
          {{ t('account.password.current') }}
          <input
            v-model="current"
            name="current-password"
            type="password"
            autocomplete="current-password"
            required
          />
        </label>
        <label>
          {{ t('account.password.new') }}
          <input
            v-model="next"
            name="new-password"
            type="password"
            autocomplete="new-password"
            :minlength="MIN_LENGTH"
            required
          />
        </label>
        <label>
          {{ t('account.password.again') }}
          <input
            v-model="again"
            name="new-password-again"
            type="password"
            autocomplete="new-password"
            :minlength="MIN_LENGTH"
            required
          />
        </label>
        <p v-if="error" class="error" role="alert">{{ error }}</p>
        <p v-if="done" class="done" role="status">{{ t('account.password.changed') }}</p>
        <button type="submit" :disabled="busy">{{ t('account.password.submit') }}</button>
      </form>
    </template>
  </main>
</template>

<style scoped>
.account {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  padding: 32px 16px;
}

form,
.card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 340px;
  padding: 24px;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
}

h1 {
  width: min(340px, 100%);
  margin: 0;
  font-size: 22px;
}

h2 {
  margin: 0 0 4px;
  font-size: 18px;
}

form,
.card {
  max-width: 100%;
  box-sizing: border-box;
}

label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 14px;
}

.notice {
  margin: 0;
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid var(--fm-accent);
  font-size: 13px;
}

.hint {
  margin: 0;
  color: var(--fm-muted);
  font-size: 13px;
}

.error {
  margin: 0;
  color: var(--fm-error);
  font-size: 13px;
}

.done {
  margin: 0;
  color: var(--fm-ok);
  font-size: 13px;
}
</style>
