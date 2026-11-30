/**
 * Telling people an alarm is waiting (ADR-0027): a short tone in the page, and a
 * browser notification when they allowed them. Both are this browser's choices,
 * remembered in it; either may be missing (no Web Audio, notifications refused).
 */
import type { AlarmOccurrence } from '@floormesh/contracts'
import type { Priority } from './alarms'

const SOUND_KEY = 'floormesh.alarms.sound'

/** Tones by priority: higher and more often for the more pressing ones. */
const TONES: Record<Priority, { hz: number; beeps: number } | null> = {
  urgent: { hz: 880, beeps: 3 },
  high: { hz: 660, beeps: 2 },
  medium: { hz: 520, beeps: 1 },
  low: null,
}

export function soundOn(): boolean {
  try {
    return localStorage.getItem(SOUND_KEY) !== 'off'
  } catch {
    return true
  }
}

export function setSound(on: boolean): void {
  try {
    localStorage.setItem(SOUND_KEY, on ? 'on' : 'off')
  } catch {
    // private windows: this page only
  }
}

let audio: AudioContext | null = null

/** A few short beeps for the most pressing of `alarms`. */
export function beep(alarms: readonly AlarmOccurrence[]): void {
  const priority = (['urgent', 'high', 'medium', 'low'] as const).find((p) =>
    alarms.some((a) => a.priority === p),
  )
  const tone = priority ? TONES[priority] : null
  const Context = globalThis.AudioContext
  if (!tone || !Context || !soundOn()) return
  try {
    audio ??= new Context()
    const start = audio.currentTime
    for (let i = 0; i < tone.beeps; i++) {
      const oscillator = audio.createOscillator()
      const gain = audio.createGain()
      oscillator.frequency.value = tone.hz
      gain.gain.value = 0.08
      oscillator.connect(gain).connect(audio.destination)
      oscillator.start(start + i * 0.25)
      oscillator.stop(start + i * 0.25 + 0.15)
    }
  } catch {
    // the page may not play sound before a click: the bar still shows it
  }
}

export function canNotify(): boolean {
  return typeof Notification !== 'undefined'
}

export function notifying(): boolean {
  return canNotify() && Notification.permission === 'granted'
}

export async function askToNotify(): Promise<boolean> {
  if (!canNotify()) return false
  return (await Notification.requestPermission()) === 'granted'
}

/** A browser notification for each alarm (at most three), when allowed. */
export function notifyOf(alarms: readonly AlarmOccurrence[], view: string): void {
  if (!notifying()) return
  for (const alarm of alarms.slice(0, 3)) {
    try {
      new Notification(`${alarm.priority.toUpperCase()}: ${alarm.title}`, {
        body: `${alarm.message ?? alarm.subject} — ${view}`,
        tag: alarm.id,
      })
    } catch {
      // some browsers only notify from a service worker
    }
  }
}
