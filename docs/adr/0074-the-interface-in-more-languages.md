# 0074. The interface in more languages

- **Status:** accepted
- **Date:** 2026-11-23

## Context

The web client's texts are written in English inside its components: some 1,750 of them in
80 components, plus the dates and numbers formatted in some 35 places, a few after the
browser's language and a few always in English. The first people who use FloorMesh on a
site speak Italian, and other sites will speak other languages.

The pages carry a Content Security Policy with `script-src 'self'` and no `unsafe-eval`
(`floormesh.api.web`): whatever turns a message into text must not build functions from
strings. The acceptance suite finds controls by their English names, and its browsers
speak English. The backend's error messages and the widgets' labels (YAML) are English
too.

## Decision

The interface speaks the languages of `frontend/src/locales`: English, the source and the
fallback, and Italian. [vue-i18n](https://vue-i18n.intlify.dev) 11 turns keys into texts,
in its composition mode.

- **Texts as TypeScript modules.** `locales/en.ts` holds the English texts by area
  (`nav`, `maps`, `editor`, …); it is the source. Each other language is a module of the
  type `Messages` that English defines. The type check then fails on a key missing,
  added or misspelt, and `t()` takes only the keys English has. A test also checks that
  no text is empty and that each names the same values (`{name}`) as English.
- **Compiled without `eval`.** vue-i18n compiles a message the first time it is used,
  into a tree it walks (its JIT compilation), not into a function: the production bundle
  has no `new Function` nor `eval`, which the build is checked for.
- **The language.** The first time, the first of the browser's languages FloorMesh
  speaks, English otherwise. A choice made since is kept: in the browser (before signing
  in, on the login page) and, once signed in, with the person (iteration 26, step 3).
  `<html lang>` follows it.
- **Dates and numbers** are written by `lib/format.ts` (`formatTime`, `formatDate`,
  `formatDateTime`, `formatNumber`) in the interface's language, through `Intl`: `13:05`
  and `25.000` in Italian. The component framed in other pages (`src/embed`) keeps the
  browser's language: it has no texts of its own to translate.
- **No text written in a translated component.** The components whose texts all come from
  the locales are listed in `eslint.config.ts` (`TRANSLATED`), where
  `@intlify/eslint-plugin-vue-i18n`'s `no-raw-text` fails on text written in their
  templates. A component joins the list when it is translated; the others fall back on
  English text as they are, until they are.
- **Italian addresses the person as «tu»**, as the wiki and the guides do.
- **Tests speak English.** Unit tests mount components in English, as the acceptance
  suite's browsers do; a test of their own covers each other language.

Out of this decision: the backend's messages (they would need codes a client translates),
the widgets' labels, and languages other than English and Italian, which a module of
texts adds (`docs/i18n.md`).

## Alternatives considered

- **Texts as JSON files**: what translation services read, but a key missing is found by a
  test, not by the type check, and keys are not typed. A JSON export from the modules can
  come when a translation service does.
- **A `t()` of our own** with typed keys: no dependency, but no plural forms, no tools,
  no lint rule ready, and contributors know vue-i18n.
- **Messages precompiled at build time** (`@intlify/unplugin-vue-i18n`): no compiler in the
  bundle, but a build plugin to keep; the JIT compiler already keeps the CSP.
- **Translating every component at once**: an iteration twice as large, and the acceptance
  suite to change everywhere; the map's path comes first (iteration 26), the rest after.

## Consequences

- A component translated has its texts in `en.ts` and in every other language's module,
  and joins `TRANSLATED`; the type check and the lint keep it so.
- Until every component is translated, an Italian interface shows English text in the
  parts not translated yet: what falls back is the component's own text, not a key.
- Dates, times and numbers follow the interface's language everywhere, not the browser's.
- Adding a language is a module of texts and its name in `LOCALES`.

## Amendment (2026-11-24)

While iteration 27 translates the rest of the client, the list is turned round: the lint
checks the template of every component but those still to translate, listed in
`src/i18n-untranslated.ts` (`UNTRANSLATED_COMPONENTS`), so that a new component is checked
from the start. The lint sees templates only; a test (`src/__tests__/script-texts.spec.ts`)
looks in scripts for English sentences, by a rule of thumb, outside the modules still to
translate (`UNTRANSLATED_SCRIPTS`: the engine's labels and messages, the web components,
some modules of `src/lib`). What reads like a sentence but no person reads, such as the
labels of the editor's undo history, is listed in the test with why. Both lists end empty.

They did on 2026-11-28, and `src/i18n-untranslated.ts` went with them: the lint checks
every component, and the test every module, with no list of exceptions; a new component
is written translated.

## Amendment (2026-11-26): what the server says, as phrases

Part of what the server says is now written in the person's language too: the agent's
proposals in a live view, the draft's checks and the warnings of FloorMesh's own
generators. Beside its English, which agents, the API and logs keep reading, the server
gives a *phrase*: a key and the values the sentence names (`Phrase`,
`floormesh.core.phrases`), numbers as numbers, and a sentence inside it, or a list of them
(why each vehicle does not fit an elevator), as phrases. A `Phrasebook` holds the English of its keys
as templates, and its `say` gives the English and the phrase at once, so that the two
cannot part; a number keeps the decimals its template writes (`{area:.1f}`). The English
of every key and those decimals are written to `contracts/phrases.json`.

The web client writes a phrase from the texts of its locales (`phrases.<key>`,
`lib/phrases.ts`) and falls back on the English when there is no phrase, or one it does not
know: a generator of another distribution warns in its own words, a build stored before
has no phrases, a client older than the server meets new keys. A test checks that every
key of `contracts/phrases.json` has a text in each language naming the same values.

A drawing's analysis and the API's errors still speak English.

## Amendment (2026-11-27): the web components speak their page's language

The components for intranet pages (`src/embed`) had no texts of their own when this was
decided; they have some (notes, the alarms' states, the search's headings), and now
speak the language of the nearest `lang`, the page's or their own, English when
FloorMesh does not speak it. Their texts are a module of their own
(`src/locales/embed`), so that the components' script stays small, and the application's
texts include it, so that one test keeps the languages alike. `<floormesh-map>` asks its
frame for its language: a page in Italian holds a view in Italian, whatever the person
chose in FloorMesh, a choice the frame does not change.
