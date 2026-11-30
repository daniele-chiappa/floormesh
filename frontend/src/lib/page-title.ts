/**
 * The browser tab's title (WCAG 2.4.2): what the page is, then FloorMesh, in the interface's
 * language — «Mappe · FloorMesh», and with the page's own subject when it has one, «Warehouse
 * B · Mappa · FloorMesh».
 */
import { effectScope, onBeforeUnmount, ref, watchEffect } from 'vue'

import { i18n } from '@/i18n'
import type { Messages } from '@/locales/en'

export type TitleKey = keyof Messages['titles']

const BRAND = 'FloorMesh'
const page = ref<TitleKey | null>(null)
const subject = ref<string | null>(null)

effectScope(true).run(() => {
  watchEffect(() => {
    if (typeof document === 'undefined') return
    const what = page.value ? i18n.global.t(`titles.${page.value}`) : null
    document.title = [subject.value, what, BRAND].filter(Boolean).join(' · ')
  })
})

/** What the route shows (the router sets it on every navigation). */
export function setPageTitle(key: TitleKey | null): void {
  page.value = key
  subject.value = null
}

let owner: symbol | null = null

/** The subject of the page shown, while it is mounted: a map's or a view's title. A page
 * leaving clears only its own: the page that follows may have set its subject already. */
export function usePageSubject(name: () => string | null | undefined): void {
  const mine = Symbol('page')
  const stop = watchEffect(() => {
    owner = mine
    subject.value = name() || null
  })
  onBeforeUnmount(() => {
    stop()
    if (owner === mine) subject.value = null
  })
}
