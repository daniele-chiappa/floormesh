<script setup lang="ts">
/**
 * The alarm rules (ADR-0027): what raises alarms, for everyone signed in to
 * read; people with `alarms:manage` write them as YAML, checked before saving.
 * Each view shows its own alarms (its Alarms panel).
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  checkRule,
  createRule,
  deleteRule,
  fetchRuleYaml,
  fetchRules,
  updateRule,
} from '@/api/alarms'
import { ApiError } from '@/api/http'
import type { AlarmRuleInfo } from '@floormesh/contracts'
import HelpLink from '@/components/HelpLink.vue'
import { PRIORITY_COLORS } from '@/lib/alarms'
import { formatNumber } from '@/lib/format'
import { useSession } from '@/stores/session'

const TEMPLATE = `id: new-rule
title: A new alarm rule
priority: medium # urgent | high | medium | low
scope: entity # entity | place | event
kinds: []
when: "status == 'error'"
delay: 30s
clear_delay: 10s
message: "{id} is in error"
`

const { t } = useI18n()
const session = useSession()
const canManage = computed(() => !!session.user?.can_manage_alarms)
const rules = ref<AlarmRuleInfo[]>([])
const failure = ref<string | null>(null)
const editing = ref<{ id: string | null; revision: number; yaml: string } | null>(null)
const problems = ref<string[]>([])
const notice = ref<string | null>(null)
const busy = ref(false)

function message(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error)
}

async function load(): Promise<void> {
  try {
    rules.value = await fetchRules()
    failure.value = null
  } catch (error) {
    failure.value = message(error)
  }
}

onMounted(load)

async function edit(rule: AlarmRuleInfo | null): Promise<void> {
  problems.value = []
  notice.value = null
  editing.value = rule
    ? { id: rule.id, revision: rule.revision, yaml: await fetchRuleYaml(rule.id) }
    : { id: null, revision: 0, yaml: TEMPLATE }
}

async function check(): Promise<boolean> {
  if (!editing.value) return false
  const outcome = await checkRule(editing.value.yaml)
  problems.value = [...outcome.problems]
  if (outcome.valid) notice.value = t('alarmsPage.valid')
  return outcome.valid
}

async function save(): Promise<void> {
  const current = editing.value
  if (!current) return
  busy.value = true
  notice.value = null
  try {
    if (!(await check())) return
    const saved = current.id
      ? await updateRule(current.id, current.yaml, current.revision)
      : await createRule(current.yaml)
    notice.value = t('alarmsPage.saved', {
      id: saved.id,
      revision: formatNumber(saved.revision),
    })
    editing.value = null
    await load()
  } catch (error) {
    problems.value = [message(error)]
  } finally {
    busy.value = false
  }
}

async function remove(rule: AlarmRuleInfo): Promise<void> {
  if (!window.confirm(t('alarmsPage.deleteConfirm', { id: rule.id }))) return
  try {
    await deleteRule(rule.id)
    if (editing.value?.id === rule.id) editing.value = null
    await load()
  } catch (error) {
    failure.value = message(error)
  }
}
</script>

<template>
  <main class="page alarm-rules">
    <div class="section-head">
      <h1>{{ t('alarmsPage.title') }}</h1>
      <HelpLink guide="alarms" section="in-the-web-client" :topic="t('alarmsPage.title')" />
    </div>
    <p class="muted">{{ t('alarmsPage.intro') }}</p>
    <p v-if="failure" class="error" role="alert">{{ failure }}</p>
    <section class="card">
      <table class="list-table rules">
        <thead>
          <tr>
            <th>{{ t('alarmsPage.columns.rule') }}</th>
            <th>{{ t('alarmsPage.columns.priority') }}</th>
            <th>{{ t('alarmsPage.columns.watches') }}</th>
            <th>{{ t('alarmsPage.columns.inService') }}</th>
            <th>
              <span class="visually-hidden">{{ t('alarmsPage.columns.actions') }}</span>
            </th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rules" :key="r.id" :data-rule="r.id">
            <td :data-label="t('alarmsPage.columns.rule')">
              <strong>{{ r.title }}</strong>
              <span class="muted"> · {{ r.id }}</span>
              <div v-if="r.spec.message" class="muted">{{ r.spec.message }}</div>
            </td>
            <td :data-label="t('alarmsPage.columns.priority')">
              <span class="priority" :style="{ borderColor: PRIORITY_COLORS[r.priority] }">{{
                t(`alarmBar.priorities.${r.priority}`)
              }}</span>
            </td>
            <td :data-label="t('alarmsPage.columns.watches')">
              {{ t(`alarmsPage.scopes.${r.scope}`)
              }}<template v-if="r.spec.kinds.length"> · {{ r.spec.kinds.join(', ') }}</template
              ><template v-if="r.spec.on"> · {{ r.spec.on }}</template
              ><template v-if="r.spec.places.length">
                · {{ t('alarmsPage.inPlaces', { places: r.spec.places.join(', ') }) }}</template
              >
            </td>
            <td :data-label="t('alarmsPage.columns.inService')">
              {{ r.enabled ? t('alarmsPage.inService') : t('alarmsPage.outOfService') }}
            </td>
            <td class="row-actions">
              <button type="button" name="edit-rule" @click="edit(r)">
                {{ canManage ? t('alarmsPage.edit') : t('alarmsPage.yaml') }}
              </button>
              <button v-if="canManage" type="button" name="delete-rule" @click="remove(r)">
                {{ t('alarmsPage.delete') }}
              </button>
            </td>
          </tr>
          <tr v-if="!rules.length">
            <td colspan="5" class="muted">{{ t('alarmsPage.none') }}</td>
          </tr>
        </tbody>
      </table>
      <div v-if="canManage" class="actions">
        <button class="primary" type="button" name="new-rule" @click="edit(null)">
          {{ t('alarmsPage.new') }}
        </button>
      </div>
    </section>
    <section v-if="editing" class="card editor">
      <h2>{{ editing.id ? t('alarmsPage.rule', { id: editing.id }) : t('alarmsPage.new') }}</h2>
      <textarea
        v-model="editing.yaml"
        name="rule-yaml"
        spellcheck="false"
        rows="16"
        :readonly="!canManage"
        :aria-label="t('alarmsPage.yamlLabel')"
      />
      <ul v-if="problems.length" class="problems" role="alert">
        <li v-for="(p, i) in problems" :key="i">{{ p }}</li>
      </ul>
      <p v-if="notice" class="ok" role="status">{{ notice }}</p>
      <div class="actions">
        <template v-if="canManage">
          <button type="button" name="check-rule" :disabled="busy" @click="check">
            {{ t('alarmsPage.check') }}
          </button>
          <button type="button" name="save-rule" class="primary" :disabled="busy" @click="save">
            {{ t('alarmsPage.save') }}
          </button>
        </template>
        <button type="button" @click="editing = null">{{ t('alarmsPage.close') }}</button>
      </div>
    </section>
  </main>
</template>

<style scoped>
/* As the alarm bar's counts: the priority's colour on the edge, from the template, the
   theme's text on its surface (WCAG 1.4.3): white on the high and medium ones was too faint. */
.priority {
  padding: 0 6px 0 4px;
  border: 1px solid;
  border-left-width: 6px;
  border-radius: 3px;
  background: var(--fm-surface);
  color: var(--fm-fg);
  font-weight: 600;
  font-size: 11px;
  text-transform: uppercase;
}

.row-actions {
  white-space: nowrap;
}

/* Targets of 24 px at least (WCAG 2.5.8). */
button {
  min-height: 24px;
}

/* Ids, titles and messages break rather than widen the page. */
.alarm-rules {
  overflow-wrap: anywhere;
}

.editor textarea {
  box-sizing: border-box;
  width: 100%;
  font-family: ui-monospace, monospace;
  font-size: 12px;
}

.problems {
  color: var(--fm-error);
}

.ok {
  color: var(--fm-ok);
}

.error {
  color: var(--fm-error);
}

.muted {
  color: var(--fm-muted);
}

/* At 320 px the rules stack: one rule a block, each cell named (WCAG 1.4.10). */
@media (max-width: 40rem) {
  .rules thead {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
  }

  .rules,
  .rules tbody,
  .rules tr,
  .rules td {
    display: block;
  }

  .rules tr {
    padding: 0.4rem 0;
    border-bottom: 1px solid var(--fm-border);
  }

  .rules td {
    padding: 0.1rem 0;
    border: 0;
  }

  .rules td[data-label]::before {
    content: attr(data-label) ': ';
    color: var(--fm-muted);
    font-size: 0.8rem;
  }
}
</style>
