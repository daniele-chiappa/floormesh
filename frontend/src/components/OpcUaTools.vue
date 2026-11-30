<script setup lang="ts">
/**
 * What an `opcua` instance's editor adds (ADR-0054): FloorMesh's own certificate, to
 * download for the servers to trust (and renew); the server's certificate the test
 * stopped at, to accept; and the server's address space, browsed with the instance's
 * security, to add its variables to a device without writing NodeIds.
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'

import {
  OPCUA_CERTIFICATE_FILE,
  browseOpcUa,
  fetchOpcUaCertificate,
  renewOpcUaCertificate,
} from '@/api/connectors'
import { ApiError } from '@/api/http'
import type {
  BrowsedNode,
  CertificateInfo,
  ConnectorInstance,
  ConnectorProbe,
  OpcUaBrowse,
} from '@floormesh/contracts'

const props = defineProps<{
  /** The definition as the editor has it now, saved or not. */
  source: () => ConnectorInstance | null
  probe: ConnectorProbe | null
  readonly: boolean
}>()
const emit = defineEmits<{
  accept: [sha256: string]
  add: [device: string, node: { attribute: string; node: string }]
}>()
const { t } = useI18n()

const certificate = ref<CertificateInfo | null>(null)
const browsed = ref<OpcUaBrowse | null>(null)
/** Where the browse is: the nodes opened from the Objects folder, with their names. */
const trail = ref<{ node: string; name: string }[]>([])
const device = ref('')
const error = ref<string | null>(null)
const busy = ref(false)

const devices = computed(() => {
  const config = props.source()?.config as { devices?: { id?: string }[] } | undefined
  return (config?.devices ?? []).map((d) => d.id ?? '').filter((id) => id !== '')
})
const offered = computed(() => props.probe?.certificate ?? null)
const trusted = computed(() => {
  const config = props.source()?.config as { trusted?: string[] } | undefined
  return new Set(config?.trusted ?? [])
})

function failed(failure: unknown): string {
  return failure instanceof ApiError || failure instanceof Error ? failure.message : String(failure)
}

async function load(): Promise<void> {
  try {
    certificate.value = await fetchOpcUaCertificate()
  } catch (failure) {
    error.value = failed(failure)
  }
}

async function renew(): Promise<void> {
  if (!window.confirm(t('opcUaTools.renewAsk'))) return
  busy.value = true
  try {
    certificate.value = await renewOpcUaCertificate()
  } catch (failure) {
    error.value = failed(failure)
  } finally {
    busy.value = false
  }
}

/** The children of a node: the Objects folder (`at` -1), a node of the trail, or a child. */
async function browse(target: string | null, nextTrail: { node: string; name: string }[]) {
  const definition = props.source()
  if (!definition) return
  busy.value = true
  error.value = null
  try {
    browsed.value = await browseOpcUa(definition, target)
    trail.value = nextTrail
  } catch (failure) {
    error.value = failed(failure)
  } finally {
    busy.value = false
  }
}

const browseRoot = () => browse(null, [])
const browseBack = (at: number) => browse(trail.value[at]!.node, trail.value.slice(0, at + 1))
const browseInto = (child: BrowsedNode) =>
  browse(child.node, [...trail.value, { node: child.node, name: child.display_name }])

/** `OilTemperature`, `Oil Temperature` → `oil_temperature`. */
function attributeName(name: string): string {
  const snake = name
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .replace(/[^A-Za-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .toLowerCase()
  return /^[a-z0-9]/.test(snake) ? snake : `n_${snake}`
}

function add(node: BrowsedNode): void {
  const target = device.value.trim()
  if (target) emit('add', target, { attribute: attributeName(node.browse_name), node: node.node })
}

function shown(value: unknown): string {
  if (value === null || value === undefined) return ''
  const text = typeof value === 'string' ? value : JSON.stringify(value)
  return text.length > 60 ? `${text.slice(0, 57)}…` : text
}

onMounted(load)
</script>

<template>
  <section class="opcua" data-opcua-tools>
    <p v-if="error" class="error" role="alert">{{ error }}</p>

    <div v-if="offered" class="offered" data-server-certificate>
      <p>
        <strong>{{ t('opcUaTools.untrusted') }}</strong> {{ t('opcUaTools.checkThumbprint') }}
      </p>
      <dl>
        <dt>{{ t('opcUaTools.sha256') }}</dt>
        <dd class="code">{{ offered.sha256 }}</dd>
        <dt>{{ t('opcUaTools.sha1') }}</dt>
        <dd class="code">{{ offered.sha1 }}</dd>
        <dt>{{ t('opcUaTools.subject') }}</dt>
        <dd>{{ offered.subject }}</dd>
        <dt>{{ t('opcUaTools.validUntil') }}</dt>
        <dd>{{ offered.not_after.slice(0, 10) }}</dd>
      </dl>
      <button
        v-if="!readonly"
        type="button"
        class="primary"
        :disabled="trusted.has(offered.sha256)"
        @click="emit('accept', offered.sha256)"
      >
        {{ t('opcUaTools.accept') }}
      </button>
    </div>

    <details class="own" data-own-certificate>
      <summary>{{ t('opcUaTools.own') }}</summary>
      <template v-if="certificate">
        <dl>
          <dt>{{ t('opcUaTools.applicationUri') }}</dt>
          <dd class="code">{{ certificate.application_uri }}</dd>
          <dt>{{ t('opcUaTools.sha1') }}</dt>
          <dd class="code">{{ certificate.sha1 }}</dd>
          <dt>{{ t('opcUaTools.sha256') }}</dt>
          <dd class="code">{{ certificate.sha256 }}</dd>
          <dt>{{ t('opcUaTools.validUntil') }}</dt>
          <dd>{{ certificate.not_after.slice(0, 10) }}</dd>
        </dl>
        <p v-if="!certificate.kept" class="muted">
          {{ t('opcUaTools.notKept') }}
        </p>
        <div class="actions">
          <a :href="OPCUA_CERTIFICATE_FILE" download="floormesh-opcua.der">{{
            t('opcUaTools.download')
          }}</a>
          <button v-if="!readonly" type="button" :disabled="busy" @click="renew">
            {{ t('opcUaTools.renew') }}
          </button>
        </div>
      </template>
    </details>

    <div class="browse">
      <div class="actions">
        <button type="button" :disabled="busy" data-browse @click="browseRoot">
          {{ t('opcUaTools.browse') }}
        </button>
        <label v-if="browsed && !readonly" class="device">
          {{ t('opcUaTools.addTo') }}
          <input v-model="device" name="browse-device" list="opcua-devices" placeholder="PRESS-1" />
          <datalist id="opcua-devices">
            <option v-for="id of devices" :key="id" :value="id" />
          </datalist>
        </label>
      </div>
      <template v-if="browsed">
        <nav class="trail" :aria-label="t('opcUaTools.where')">
          <a href="#" @click.prevent="browseRoot">{{ t('opcUaTools.objects') }}</a>
          <template v-for="(step, index) of trail" :key="step.node">
            › <a href="#" @click.prevent="browseBack(index)">{{ step.name }}</a>
          </template>
        </nav>
        <table class="nodes">
          <tr v-for="child of browsed.children" :key="child.node" :data-node="child.node">
            <td>
              <a v-if="child.node_class === 'Object'" href="#" @click.prevent="browseInto(child)">{{
                child.display_name
              }}</a>
              <span v-else>{{ child.display_name }}</span>
            </td>
            <td class="muted">
              {{ child.node_class
              }}<template v-if="child.data_type"> · {{ child.data_type }}</template>
            </td>
            <td class="value">{{ shown(child.value) }}</td>
            <td>
              <button
                v-if="child.node_class === 'Variable' && !readonly"
                type="button"
                :disabled="!device.trim()"
                :title="child.node"
                @click="add(child)"
              >
                {{ t('opcUaTools.add') }}
              </button>
            </td>
          </tr>
          <tr v-if="!browsed.children.length">
            <td colspan="4" class="muted">{{ t('opcUaTools.empty') }}</td>
          </tr>
        </table>
        <p v-if="browsed.truncated" class="muted">{{ t('opcUaTools.truncated') }}</p>
      </template>
    </div>
  </section>
</template>

<style scoped>
.opcua {
  display: grid;
  gap: 0.75rem;
  margin-top: 1rem;
  /* NodeIds, thumbprints and values break rather than widen the page. */
  overflow-wrap: anywhere;
}
.offered {
  border: 1px solid var(--fm-warning);
  border-radius: 6px;
  padding: 0.5rem 0.75rem;
}
dl {
  display: grid;
  grid-template-columns: max-content minmax(0, 1fr);
  gap: 0.15rem 0.75rem;
  margin: 0.5rem 0;
}
dd {
  margin: 0;
  overflow-wrap: anywhere;
}
.code {
  font-family: monospace;
  font-size: 0.85em;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.5rem;
}
/* Targets of 24 px at least (WCAG 2.5.8): the buttons, the summary, the download, the
   trail's and the nodes' links. */
button,
summary,
a {
  min-height: 24px;
}
summary {
  line-height: 24px;
  cursor: pointer;
}
a {
  display: inline-flex;
  align-items: center;
  min-width: 24px;
}
.trail {
  margin: 0.5rem 0;
}
.nodes {
  width: 100%;
  border-collapse: collapse;
}
.nodes td {
  padding: 0.2rem 0.4rem;
  border-bottom: 1px solid var(--fm-border);
}
.value {
  font-family: monospace;
  font-size: 0.85em;
}
/* 320 px wide, nothing scrolls sideways (WCAG 1.4.10): a certificate's names above their
   values, the device's field on a line of its own, a node's cells one after the other. */
@media (max-width: 480px) {
  dl {
    grid-template-columns: minmax(0, 1fr);
  }
  dd {
    margin-bottom: 0.25rem;
  }
  .device {
    display: grid;
    gap: 0.25rem;
    width: 100%;
  }
  .device input {
    box-sizing: border-box;
    width: 100%;
  }
  .nodes,
  .nodes tbody {
    display: block;
  }
  .nodes tr {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0 0.5rem;
    padding: 0.25rem 0;
    border-bottom: 1px solid var(--fm-border);
  }
  .nodes td {
    padding: 0;
    border: 0;
  }
}
</style>
