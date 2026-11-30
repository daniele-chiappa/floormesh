import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type {
  CertificateInfo,
  ConnectorInstance,
  ConnectorProbe,
  OpcUaBrowse,
} from '@floormesh/contracts'
import { declarationsOf } from '@/__tests__/style-rules'
import { setLocale } from '@/i18n'
import OpcUaTools from '../OpcUaTools.vue'
import source from '../OpcUaTools.vue?raw'

const own: CertificateInfo = {
  application_uri: 'urn:floormesh:plant:1a2b3c4d',
  subject: 'O=FloorMesh,CN=FloorMesh@plant',
  sha256: '11:22',
  sha1: 'AA:BB',
  not_before: '2026-10-10T00:00:00Z',
  not_after: '2031-10-10T00:00:00Z',
  pem: '-----BEGIN CERTIFICATE-----',
  kept: true,
}
const root: OpcUaBrowse = {
  node: 'i=85',
  truncated: false,
  children: [
    {
      node: 'nsu=urn:plc;s=Press1',
      browse_name: 'Press1',
      display_name: 'Press 1',
      node_class: 'Object',
      data_type: null,
      value: null,
      writable: false,
    },
  ],
}
const press: OpcUaBrowse = {
  node: 'nsu=urn:plc;s=Press1',
  truncated: false,
  children: [
    {
      node: 'nsu=urn:plc;s=Press1.OilTemperature',
      browse_name: 'OilTemperature',
      display_name: 'Oil temperature',
      node_class: 'Variable',
      data_type: 'Double',
      value: 41.5,
      writable: false,
    },
  ],
}

const fetchOpcUaCertificate = vi.hoisted(() => vi.fn<() => Promise<CertificateInfo>>())
const renewOpcUaCertificate = vi.hoisted(() => vi.fn<() => Promise<CertificateInfo>>())
const browseOpcUa = vi.hoisted(() =>
  vi.fn<(definition: ConnectorInstance, node: string | null) => Promise<OpcUaBrowse>>(),
)
vi.mock('@/api/connectors', () => ({
  OPCUA_CERTIFICATE_FILE: '/api/connectors/opcua/certificate.der',
  fetchOpcUaCertificate,
  renewOpcUaCertificate,
  browseOpcUa,
}))

const definition: ConnectorInstance = {
  id: 'presses',
  type: 'opcua',
  enabled: true,
  lost_after: null,
  manual_positions: false,
  config: { endpoint: 'opc.tcp://plc:4840', trusted: [], devices: [{ id: 'PRESS-1' }] },
}

function tools(probe: ConnectorProbe | null = null) {
  fetchOpcUaCertificate.mockResolvedValue(own)
  return mount(OpcUaTools, { props: { source: () => definition, probe, readonly: false } })
}

describe('OpcUaTools', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    setLocale('en', false)
  })

  it("shows FloorMesh's certificate to download", async () => {
    const view = tools()
    await flushPromises()
    const shown = view.get('[data-own-certificate]')
    expect(shown.text()).toContain('urn:floormesh:plant:1a2b3c4d')
    expect(shown.text()).toContain('AA:BB')
    expect(shown.get('a').attributes('href')).toBe('/api/connectors/opcua/certificate.der')
  })

  it('accepts the certificate a test stopped at', async () => {
    const probe: ConnectorProbe = {
      ok: false,
      message: "UntrustedServerError: the server's certificate is not trusted",
      certificate: {
        sha256: '3F:A2',
        sha1: '1B:07',
        subject: 'CN=PLC-5',
        not_after: '2031-04-30T00:00:00Z',
      },
    }
    const view = tools(probe)
    await flushPromises()
    const offered = view.get('[data-server-certificate]')
    expect(offered.text()).toContain('3F:A2')
    expect(offered.text()).toContain('2031-04-30')
    await offered.get('button').trigger('click')
    expect(view.emitted('accept')).toEqual([['3F:A2']])
  })

  it('browses the server and adds a variable to a device', async () => {
    browseOpcUa.mockResolvedValueOnce(root).mockResolvedValueOnce(press)
    const view = tools()
    await flushPromises()
    await view.get('[data-browse]').trigger('click')
    await flushPromises()
    expect(browseOpcUa).toHaveBeenLastCalledWith(definition, null)
    await view.get('[data-node="nsu=urn:plc;s=Press1"] a').trigger('click')
    await flushPromises()
    expect(browseOpcUa).toHaveBeenLastCalledWith(definition, 'nsu=urn:plc;s=Press1')
    expect(view.get('.trail').text()).toContain('Press 1')
    const row = view.get('[data-node="nsu=urn:plc;s=Press1.OilTemperature"]')
    expect(row.text()).toContain('Double')
    expect(row.text()).toContain('41.5')
    await view.get('input[name=browse-device]').setValue('PRESS-1')
    await row.get('button').trigger('click')
    expect(view.emitted('add')).toEqual([
      ['PRESS-1', { attribute: 'oil_temperature', node: 'nsu=urn:plc;s=Press1.OilTemperature' }],
    ])
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    browseOpcUa.mockResolvedValueOnce({ node: 'i=85', truncated: true, children: [] })
    const view = tools({
      ok: false,
      message: "UntrustedServerError: the server's certificate is not trusted",
      certificate: { sha256: '3F:A2', sha1: '1B:07', subject: 'CN=PLC-5', not_after: '2031-04-30' },
    })
    await flushPromises()

    const offered = view.get('[data-server-certificate]')
    expect(offered.get('strong').text()).toBe('Il certificato del server non è ancora attendibile.')
    expect(offered.findAll('dt').map((dt) => dt.text())).toEqual([
      'SHA-256',
      'SHA-1',
      'Soggetto',
      'Valido fino al',
    ])
    expect(offered.get('button').text()).toBe('Accetta questo certificato')
    const own = view.get('[data-own-certificate]')
    expect(own.get('summary').text()).toBe(
      'Il certificato di FloorMesh, che i server devono considerare attendibile',
    )
    expect(own.get('a').text()).toBe('Scarica (DER)')
    await own.get('button').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      'Un nuovo certificato per FloorMesh: ogni server dovrà considerarlo di nuovo attendibile. Lo rinnovi?',
    )
    expect(renewOpcUaCertificate).not.toHaveBeenCalled()

    const browse = view.get('[data-browse]')
    expect(browse.text()).toBe('Esplora il server')
    await browse.trigger('click')
    await flushPromises()
    expect(view.get('.trail').attributes('aria-label')).toBe('Dove sei nel server')
    expect(view.get('.browse label').text()).toBe('Aggiungi al dispositivo')
    expect(view.get('.nodes').text()).toBe("Non c'è niente qui sotto.")
    expect(view.get('.browse p.muted').text()).toBe('Ci sono più nodi di quelli elencati qui.')
  })

  it('keeps its targets 24 px tall and fits a screen 320 px wide (WCAG 2.5.8, 1.4.10)', () => {
    for (const target of ['button', 'summary', 'a']) {
      expect({ [target]: declarationsOf(source, target)['min-height'] }).toEqual({
        [target]: '24px',
      })
    }
    expect(declarationsOf(source, 'a')['min-width']).toBe('24px')
    expect(declarationsOf(source, '.opcua')['overflow-wrap']).toBe('anywhere')
    const narrow = (selector: string) => declarationsOf(source, selector, '(max-width: 480px)')
    expect(narrow('dl')['grid-template-columns']).toBe('minmax(0, 1fr)')
    expect(narrow('.device').display).toBe('grid')
    expect(narrow('.device input').width).toBe('100%')
    expect(narrow('.nodes').display).toBe('block')
    expect(narrow('.nodes tr')).toMatchObject({ display: 'flex', 'flex-wrap': 'wrap' })
  })
})
