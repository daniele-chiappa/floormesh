import { flushPromises, mount } from '@vue/test-utils'
import { beforeAll, describe, expect, it, vi } from 'vitest'

import AddFloorDialog from '@/components/AddFloorDialog.vue'
import { ApiError } from '@/api/http'
import type { FloorRow } from '@/lib/floors'

const FLOORS: FloorRow[] = [
  { id: 'hall-g', name: 'Ground', elevation: 0, height: 4.5, sources: [] },
]

beforeAll(() => {
  // jsdom has the element, not always its modal behaviour.
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) {
    this.open = true
  }
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) {
    this.open = false
  }
})

async function dialog(create: (fields: { name: string; elevation: number }) => Promise<void>) {
  const wrapper = mount(AddFloorDialog, {
    props: { floors: FLOORS, create },
    attachTo: document.body,
  })
  await (wrapper.vm as unknown as { open: () => Promise<void> }).open()
  return wrapper
}

describe('adding a floor', () => {
  it('proposes the next name and the elevation above the top floor', async () => {
    const create = vi.fn<(fields: { name: string; elevation: number }) => Promise<void>>(
      async () => {},
    )
    const wrapper = await dialog(create)

    expect((wrapper.get('dialog').element as HTMLDialogElement).open).toBe(true)
    expect((wrapper.get('input[name=floor-name]').element as HTMLInputElement).value).toBe(
      'Floor 1',
    )
    expect((wrapper.get('input[name=floor-elevation]').element as HTMLInputElement).value).toBe(
      '4.5',
    )
    await wrapper.get('input[name=floor-name]').setValue('Mezzanine')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(create).toHaveBeenCalledWith({ name: 'Mezzanine', elevation: 4.5 })
    expect((wrapper.get('dialog').element as HTMLDialogElement).open).toBe(false)
    wrapper.unmount()
  })

  it('stays open and says why when the floor is refused', async () => {
    const wrapper = await dialog(async () => {
      throw new ApiError(412, 'the draft changed since you loaded it')
    })
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role=alert]').text()).toBe('the draft changed since you loaded it')
    expect((wrapper.get('dialog').element as HTMLDialogElement).open).toBe(true)
    wrapper.unmount()
  })
})
