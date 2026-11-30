import { describe, expect, it } from 'vitest'
import { noticeState, takeNotice } from '../notices'

describe('notices carried to the next page', () => {
  it('are said once, the rest of the state kept', () => {
    window.history.replaceState({ back: '/maps/a/edit/F0', ...noticeState('Published.') }, '')

    expect(takeNotice()).toBe('Published.')
    expect(window.history.state).toEqual({ back: '/maps/a/edit/F0' })
    expect(takeNotice()).toBeNull()
  })

  it('are nothing when the state carries none, or something else', () => {
    window.history.replaceState(null, '')
    expect(takeNotice()).toBeNull()
    window.history.replaceState({ notice: 3 }, '')
    expect(takeNotice()).toBeNull()
  })
})
