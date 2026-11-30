import { createApp } from 'vue'
import { createPinia } from 'pinia'

import App from './App.vue'
import { currentLocale, i18n, setLocale } from './i18n'
import { giveEngineTexts } from './lib/engine-texts'
import router from './router'

setLocale(currentLocale(), false) // the page's `lang`, from the language chosen
giveEngineTexts() // the map's measures and hints in the same language

const app = createApp(App)

app.use(createPinia())
app.use(i18n)
app.use(router)

app.mount('#app')
