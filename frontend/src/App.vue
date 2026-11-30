<script setup lang="ts">
import { RouterView, useRoute } from 'vue-router'

import AppHeader from '@/components/AppHeader.vue'

const route = useRoute()
</script>

<template>
  <AppHeader v-if="!route.meta.bare && route.query.embed !== '1'" />
  <!-- The editor reads its floor once: another floor's is another page, not another query. -->
  <RouterView v-slot="{ Component, route: shown }">
    <component :is="Component" :key="shown.name === 'map-edit' ? shown.path : undefined" />
  </RouterView>
</template>

<style>
:root {
  color-scheme: light dark;
  --fm-bg: #f6f7f9;
  --fm-fg: #1d232b;
  --fm-muted: #5d6773;
  --fm-surface: #ffffff;
  --fm-border: #d9dee4;
  --fm-ok: #1f7a4d;
  --fm-error: #b3261e;
  --fm-warning: #8a5a00;
  --fm-accent: #1f6feb;
  /* Text on the accent and on the error colour: white on the light theme's, dark on the
     dark theme's lighter ones. */
  --fm-on-accent: #ffffff;
  --fm-on-error: #ffffff;
  font-family: system-ui, sans-serif;
  background: var(--fm-bg);
  color: var(--fm-fg);
}

@media (prefers-color-scheme: dark) {
  :root {
    --fm-bg: #14181d;
    --fm-fg: #e6e9ed;
    --fm-muted: #9aa4af;
    --fm-surface: #1d232b;
    --fm-border: #2e3742;
    --fm-ok: #5cc592;
    --fm-error: #f2837b;
    --fm-warning: #e3b341;
    --fm-accent: #58a6ff;
    --fm-on-accent: #14181d;
    --fm-on-error: #14181d;
  }
}

body {
  margin: 0;
}

/* Management pages: plain building blocks shared by the forms. */
.page {
  max-width: 64rem;
  margin: 0 auto;
  padding: 1.5rem 1rem 3rem;
}

.page h1 {
  margin: 0 0 1rem;
  font-size: 1.4rem;
}

.card {
  margin-bottom: 1rem;
  padding: 1rem 1.2rem;
  background: var(--fm-surface);
  border: 1px solid var(--fm-border);
  border-radius: 8px;
}

.card h2 {
  margin: 0 0 0.75rem;
  font-size: 1.05rem;
}

.fields {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(14rem, 1fr));
  gap: 0.75rem 1rem;
}

.fields label,
label.field {
  display: flex;
  flex-direction: column;
  gap: 0.25rem;
  font-size: 0.85rem;
  color: var(--fm-muted);
}

input,
select,
textarea,
button {
  font: inherit;
}

input:not([type='checkbox']):not([type='radio']),
select,
textarea {
  padding: 0.35rem 0.5rem;
  border: 1px solid var(--fm-border);
  border-radius: 5px;
  background: var(--fm-bg);
  color: var(--fm-fg);
}

textarea.code {
  width: 100%;
  min-height: 18rem;
  box-sizing: border-box;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.85rem;
}

button,
a.button {
  padding: 0.35rem 0.8rem;
  border: 1px solid var(--fm-border);
  border-radius: 5px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  cursor: pointer;
}

a.button {
  display: inline-block;
  text-decoration: none;
}

button.primary {
  background: var(--fm-accent);
  border-color: var(--fm-accent);
  color: var(--fm-on-accent);
}

button.danger {
  color: var(--fm-error);
}

button:disabled {
  opacity: 0.5;
  cursor: default;
}

.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
  margin-top: 0.75rem;
}

/* A heading and its «?» (HelpLink) side by side, on its line; under it when there is no room. */
.section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  column-gap: 0.25rem;
}

/* What only screen readers say. */
.visually-hidden {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}

table.list-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.9rem;
}

table.list-table th,
table.list-table td {
  padding: 0.4rem 0.5rem;
  border-bottom: 1px solid var(--fm-border);
  text-align: left;
}

table.list-table th {
  color: var(--fm-muted);
  font-weight: 500;
}

.muted {
  color: var(--fm-muted);
}

.problems {
  margin: 0.5rem 0 0;
  padding-left: 1.2rem;
  color: var(--fm-error);
  font-size: 0.85rem;
}

.ok {
  color: var(--fm-ok);
}

.error {
  color: var(--fm-error);
}
</style>
