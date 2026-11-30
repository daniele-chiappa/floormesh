/**
 * Components mounted in unit tests speak English, as the e2e's browsers do: the texts the
 * tests look for are the English ones (ADR-0074).
 */
import { config } from '@vue/test-utils'

import { i18n, setLocale } from '@/i18n'

setLocale('en', false)
config.global.plugins.push(i18n)
