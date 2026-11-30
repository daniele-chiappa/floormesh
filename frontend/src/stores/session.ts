/** Who is signed in. The UI adapts to it; the server decides everything anyway. */

import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'

import { fetchAuthConfig, fetchMe, login as signIn, logout as signOut } from '@/api/auth'
import { askedLocale, i18n, isLocale, setLocale } from '@/i18n'
import type { AuthConfig, CurrentUser } from '@floormesh/contracts'

export const useSession = defineStore('session', () => {
  const user = ref<CurrentUser | null>(null)
  const config = ref<AuthConfig | null>(null)
  const loaded = ref(false)
  let loading: Promise<void> | null = null

  function load(): Promise<void> {
    loading ??= Promise.all([fetchMe(), fetchAuthConfig().catch(() => null)]).then(([me, auth]) => {
      user.value = me
      config.value = auth
      loaded.value = true
    })
    return loading
  }

  async function login(identifier: string, password: string): Promise<void> {
    user.value = await signIn(identifier, password)
    loaded.value = true
  }

  /** Who is signed in, asked again (after a change to the account). */
  async function reload(): Promise<void> {
    user.value = await fetchMe()
  }

  async function logout(): Promise<void> {
    try {
      await signOut()
    } finally {
      user.value = null
    }
  }

  // The language the person chose goes with them, over the browser's (ADR-0074); one they
  // never chose leaves the browser's. A page embedding the view asks for its own.
  watch(user, (who) => {
    if (isLocale(who?.locale) && askedLocale() === null) setLocale(who.locale)
  })

  const signedIn = computed(() => user.value !== null)
  const loginLabel = computed(() =>
    i18n.global.t(config.value?.login_field === 'email' ? 'login.email' : 'login.username'),
  )

  return { user, config, loaded, signedIn, loginLabel, load, login, reload, logout }
})
