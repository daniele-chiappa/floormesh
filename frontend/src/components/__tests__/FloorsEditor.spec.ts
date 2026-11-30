import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'

import FloorsEditor from '../FloorsEditor.vue'

const FLOORS = [
  { id: 'F0', name: 'Ground floor', elevation: 0 },
  { id: 'F1', elevation: 4.5, height: 3.2, sources: [] },
  { id: 'F2', elevation: 8 },
]

describe('the floors editor (ADR-0062)', () => {
  it('says how high each storey is: its own height, the gap to the floor above, or none', () => {
    const editor = mount(FloorsEditor, { props: { floors: FLOORS } })
    const height = (id: string) => editor.find(`input[name="floor-${id}-height"]`)

    expect(height('F0').attributes('placeholder')).toBe('4.5: to the floor above')
    expect((height('F1').element as HTMLInputElement).value).toBe('3.2')
    expect(height('F2').attributes('placeholder')).toBe('none: walls keep their own')
  })

  it('writes a floor’s height, name and elevation back, a blank one taken away', async () => {
    const editor = mount(FloorsEditor, { props: { floors: FLOORS } })

    await editor.find('input[name="floor-F0-height"]').setValue('4,2')
    await editor.find('input[name="floor-F1-height"]').setValue('')
    await editor.find('input[name="floor-F2-name"]').setValue('Roof')
    await editor.find('input[name="floor-F2-height"]').setValue('-1') // no storey is that high

    const [first, second, third] = editor.emitted('update:floors')!.map((e) => e[0] as unknown[])
    expect(first![0]).toEqual({ id: 'F0', name: 'Ground floor', elevation: 0, height: 4.2 })
    expect(second![1]).toEqual({ id: 'F1', elevation: 4.5, sources: [] })
    expect(third![2]).toEqual({ id: 'F2', elevation: 8, name: 'Roof' })
    expect(editor.emitted('update:floors')).toHaveLength(3)
  })

  it('writes a floor’s slab, 0.25 m under its level when it does not say', async () => {
    const floors = [...FLOORS, { id: 'F3', elevation: 12, slab: 0 }]
    const editor = mount(FloorsEditor, { props: { floors } })
    const slab = (id: string) => editor.find(`input[name="floor-${id}-slab"]`)

    expect(slab('F0').attributes('placeholder')).toBe('0.25')
    expect((slab('F3').element as HTMLInputElement).value).toBe('0') // none: a floor on its own
    await slab('F0').setValue('0,3')
    await slab('F1').setValue('-0.1') // no slab is that thin
    await slab('F3').setValue('')

    const [first, second] = editor.emitted('update:floors')!.map((e) => e[0] as unknown[])
    expect(first![0]).toEqual({ id: 'F0', name: 'Ground floor', elevation: 0, slab: 0.3 })
    expect(second![3]).toEqual({ id: 'F3', elevation: 12 })
    expect(editor.emitted('update:floors')).toHaveLength(2)
  })
})
