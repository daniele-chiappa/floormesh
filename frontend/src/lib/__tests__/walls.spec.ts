import { afterEach, describe, expect, it } from 'vitest'

import { setLocale } from '@/i18n'
import { rememberedWalls, rememberWalls, wallName, wallTitle } from '../walls'

describe('the way walls are drawn in 3D (iteration 19)', () => {
  afterEach(() => localStorage.clear())

  it('is the one this browser last chose, else the one given', () => {
    expect(rememberedWalls('floormesh.editor.walls.plant', 'cut')).toBe('cut')
    rememberWalls('floormesh.editor.walls.plant', 'low')
    expect(rememberedWalls('floormesh.editor.walls.plant', 'cut')).toBe('low')
    expect(rememberedWalls('floormesh.editor.walls.yard', 'cut')).toBe('cut') // another map
    localStorage.setItem('floormesh.editor.walls.plant', 'sideways')
    expect(rememberedWalls('floormesh.editor.walls.plant', 'high')).toBe('high')
  })
})

describe('the buttons of the ways walls are drawn', () => {
  afterEach(() => setLocale('en', false))

  it('say them in the language spoken, as the editor does', () => {
    expect(wallName('cut')).toBe('cut')
    expect(wallTitle('low')).toBe('Every wall down to its plinth')
    setLocale('it', false)
    expect(wallName('cut')).toBe('tagliati')
    expect(wallTitle('high')).toBe('Muri interi')
  })
})
