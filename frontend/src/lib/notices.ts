/**
 * What a page says to the page it goes to: a notice carried in the history entry's state,
 * shown once there (the editor's «Published.» on the map's page it goes back to).
 */

/** The state to go with a navigation that carries a notice (`router.push({ state })`). */
export const noticeState = (notice: string) => ({ notice })

/** The notice this history entry carries, if any; taken, so that going back to it or
 * reloading it does not say it again. */
export function takeNotice(history: History = window.history): string | null {
  const state = history.state as Record<string, unknown> | null
  const notice = state?.notice
  if (typeof notice !== 'string') return null
  const { notice: _taken, ...rest } = state!
  history.replaceState(rest, '')
  return notice
}
