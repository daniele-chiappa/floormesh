import { globalIgnores } from 'eslint/config'
import { defineConfigWithVueTs, vueTsConfigs } from '@vue/eslint-config-typescript'
import pluginVue from 'eslint-plugin-vue'
import pluginVitest from '@vitest/eslint-plugin'
import pluginOxlint from 'eslint-plugin-oxlint'
import skipFormatting from 'eslint-config-prettier/flat'
import vueI18n from '@intlify/eslint-plugin-vue-i18n'

export default defineConfigWithVueTs(
  {
    name: 'app/files-to-lint',
    files: ['**/*.{vue,ts,mts,tsx}'],
  },

  globalIgnores([
    '**/dist/**',
    '**/dist-ssr/**',
    '**/coverage/**',
    'e2e-report/**',
    'e2e-results/**',
    'src/generated/contracts.ts',
    'src/generated/validators.js',
  ]),

  ...pluginVue.configs['flat/essential'],
  vueTsConfigs.recommended,

  {
    // The scene engine is renderer code with no UI framework inside, so that
    // it can be embedded or replaced independently (docs/architecture.md).
    name: 'app/engine-boundary',
    files: ['packages/engine/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['vue', 'vue-router', 'pinia', '@vue/*', '*.vue'],
              message: 'src/engine must stay framework-free: talk to Vue through the engine API.',
            },
            {
              group: ['@/*'],
              message: 'the engine must not depend on the application: it is a package of its own.',
            },
          ],
        },
      ],
    },
  },

  {
    // The engine's core is what any drawing needs; FloorMesh's part is its first plugin
    // (ADR-0058): the core knows neither the plugin nor FloorMesh's contracts.
    name: 'app/engine-core-boundary',
    files: ['packages/engine/src/core/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          patterns: [
            {
              group: ['vue', 'vue-router', 'pinia', '@vue/*', '*.vue', '@/*'],
              message: 'the engine must stay framework-free and apart from the application.',
            },
            {
              group: ['**/floormesh/**', '@floormesh/contracts'],
              message: "the engine's core knows neither FloorMesh's plugin nor its contracts.",
            },
          ],
        },
      ],
    },
  },

  {
    ...pluginVitest.configs.recommended,
    files: ['src/**/__tests__/*'],
  },

  {
    // Every component's texts come from `src/locales` (ADR-0074): none written in its
    // template, in any component.
    name: 'app/translated',
    files: ['src/**/*.vue'],
    plugins: { '@intlify/vue-i18n': vueI18n },
    rules: {
      // Signs, numbers, units of measure and names of keys are not words to translate.
      '@intlify/vue-i18n/no-raw-text': [
        'error',
        { ignorePattern: '^(?:[-–—·…×+*/|:.,#()?▾▸›←↑↓▶❚⌖⇢⇄⧉%°0-9\\s]|cm|m|Tab|H)+$' },
      ],
    },
  },

  ...pluginOxlint.buildFromOxlintConfigFile('.oxlintrc.json'),

  skipFormatting,
)
