import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createShare, listShares, revokeShare } from '@/api/views'
import { setLocale } from '@/i18n'
import { formatDateTime } from '@/lib/format'
import type { ShareLinkInfo } from '@floormesh/contracts'
import ShareLinks from '../ShareLinks.vue'

vi.mock('@/api/views', () => ({
  listShares: vi.fn<() => Promise<unknown>>(),
  createShare: vi.fn<() => Promise<unknown>>(),
  revokeShare: vi.fn<() => Promise<unknown>>(),
}))

const LINKS: ShareLinkInfo[] = [
  {
    id: 'l1',
    label: 'Hall A',
    embed: true,
    has_password: true,
    status: 'active',
    expires_at: '2026-12-01T10:00:00Z',
    created_at: '2026-11-20T10:00:00Z',
    last_access_at: null,
    access_count: 12,
  },
  {
    id: 'l2',
    label: null,
    embed: false,
    has_password: false,
    status: 'revoked',
    expires_at: null,
    created_at: '2026-11-20T10:00:00Z',
    last_access_at: '2026-11-21T08:30:00Z',
    access_count: 0,
  },
]

async function links(isPublic = true) {
  const wrapper = mount(ShareLinks, { props: { slug: 'wallboard', public: isPublic } })
  await flushPromises()
  return {
    wrapper,
    heads: wrapper.findAll('th').map((th) => th.text()),
    rows: wrapper.findAll('tbody tr').map((r) => r.findAll('td').map((d) => d.text())),
  }
}

beforeEach(() => {
  vi.mocked(listShares).mockResolvedValue(LINKS)
  vi.mocked(createShare).mockResolvedValue({ link: LINKS[0]!, token: 'tok', path: '/s/tok' })
  vi.mocked(revokeShare).mockResolvedValue(undefined)
})
afterEach(() => {
  setLocale('en', false)
  vi.restoreAllMocks()
})

describe('ShareLinks', () => {
  it('lists the links of a public view, with what each has, and revokes one', async () => {
    const { wrapper, heads, rows } = await links()
    expect(heads).toEqual(['Label', 'Status', 'Options', 'Expires', 'Last access', 'Visits', ''])
    expect(rows[0]).toEqual([
      'Hall A',
      'active',
      'embed, password',
      formatDateTime(LINKS[0]!.expires_at!),
      '—',
      '12',
      'Revoke',
    ])
    expect(rows[1]!.slice(0, 4)).toEqual(['—', 'revoked', '—', '—'])

    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await wrapper.get('button.danger').trigger('click')
    expect(confirm).toHaveBeenCalledWith('Revoke "Hall A"? Open pages lose access at once.')
    expect(revokeShare).not.toHaveBeenCalled()
  })

  it('shows a new link once', async () => {
    const { wrapper } = await links()
    expect(wrapper.get('input[name=label]').attributes('placeholder')).toBe('Wall screen, hall A')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.created').text()).toContain('New link (shown only now):')
    expect(wrapper.get('.created code').text()).toBe(`${window.location.origin}/s/tok`)
  })

  it('says that only public views have links', async () => {
    const { wrapper } = await links(false)
    expect(wrapper.get('p.muted').text()).toBe(
      'Share links open public views only: make the view public (and save it) first.',
    )
  })

  it('speaks Italian', async () => {
    setLocale('it', false)
    const { wrapper, heads, rows } = await links()
    expect(wrapper.get('h2').text()).toBe('Link di condivisione')
    expect(heads).toEqual([
      'Etichetta',
      'Stato',
      'Opzioni',
      'Scadenza',
      'Ultimo accesso',
      'Visite',
      '',
    ])
    expect(rows[0]!.slice(1, 4)).toEqual([
      'attivo',
      'modalità incorporata, password',
      formatDateTime(LINKS[0]!.expires_at!),
    ])
    expect(rows[0]![3]).toContain('/12/2026') // the day before the month
    expect(rows[0]![6]).toBe('Revoca')
    expect(rows[1]![1]).toBe('revocato')
    expect(wrapper.get('label.inline').text()).toBe('Modalità incorporata (solo la mappa)')

    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    await wrapper.get('button.danger').trigger('click')
    expect(confirm).toHaveBeenCalledWith(
      'Vuoi revocare «Hall A»? Le pagine aperte perdono subito l’accesso.',
    )

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('.created').text()).toContain('Nuovo link (lo vedi solo adesso):')
    expect(wrapper.get('.created button').text()).toBe('Copia')
  })
})
