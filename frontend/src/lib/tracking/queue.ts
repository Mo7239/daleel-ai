// The events the page records about a signed-in customer's browsing (the recommender's input), sent in batches:
//
//   batch      every 5 seconds, or at once when 20 are waiting (at most 50 per request, as the API takes them)
//   once       a card on screen is counted once per page visit (`newPage()` starts a new visit)
//   closing    the tab is hidden or closed: what is waiting goes with `keepalive` (the browser still delivers it)
//   quiet      a failed send is dropped — browsing never shows an error because of tracking
//
// Only what the API needs: the unit, where it was, its place, its reason. Never what the customer typed.
import type { TrackEvent } from '@/lib/api'

export type Send = (events: TrackEvent[], keepalive: boolean) => Promise<unknown>

/** Input of `new EventQueue(...)`. */
export type QueueOptions = { flushMs?: number; flushAt?: number }

const MAX_PER_REQUEST = 50

export class EventQueue {
  #send: Send
  #flushMs: number
  #flushAt: number
  #waiting: TrackEvent[] = []
  #seen = new Set<string>()
  #timer: ReturnType<typeof setTimeout> | null = null
  #on = false

  constructor(send: Send, { flushMs = 5000, flushAt = 20 }: QueueOptions = {}) {
    this.#send = send
    this.#flushMs = flushMs
    this.#flushAt = flushAt
  }

  /** Recording is on only while a customer is signed in; turning it off forgets what was waiting. */
  setEnabled(on: boolean): void {
    this.#on = on
    if (!on) {
      this.#waiting = []
      this.#seen.clear()
      this.#stopTimer()
    }
  }

  get pending(): number {
    return this.#waiting.length
  }

  add(event: TrackEvent): void {
    if (!this.#on) return
    if (event.kind === 'impression') {
      const key = `${event.surface ?? ''}|${event.unit_code ?? ''}`
      if (this.#seen.has(key)) return
      this.#seen.add(key)
    }
    this.#waiting.push(event)
    if (this.#waiting.length >= this.#flushAt) void this.flush()
    else this.#timer ??= setTimeout(() => void this.flush(), this.#flushMs)
  }

  /** A new page: the same card on it counts again. */
  newPage(): void {
    this.#seen.clear()
  }

  /** Send everything waiting now (in requests of 50). Never throws. */
  async flush(keepalive = false): Promise<void> {
    this.#stopTimer()
    while (this.#waiting.length > 0) {
      const batch = this.#waiting.splice(0, MAX_PER_REQUEST)
      try {
        await this.#send(batch, keepalive)
      } catch {
        // offline, rate-limited, or the session ended: these events are lost, the page carries on
      }
    }
  }

  #stopTimer(): void {
    if (this.#timer !== null) clearTimeout(this.#timer)
    this.#timer = null
  }
}
