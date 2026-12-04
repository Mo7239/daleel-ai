// How a reply is typed out (ChatGPT-style): about 60 characters a second, but never longer than 2.5 seconds — a long
// answer types faster instead of making the customer wait. People who asked their system for less motion see it at once.

export const CHARS_PER_SECOND = 60
export const MAX_MS = 2500

/** Input: the reply's length. Output: how many characters to show per millisecond. */
export function revealRate(length: number): number {
  return Math.max(CHARS_PER_SECOND / 1000, length / MAX_MS)
}

/** Input: the reply's length and the milliseconds since typing started. Output: characters to show (whole words
 *  are not waited for: the cursor follows the text). */
export function shownChars(length: number, elapsedMs: number): number {
  return Math.min(length, Math.floor(elapsedMs * revealRate(length)))
}

/** True when the reply should appear at once (reduced motion, or a browser without matchMedia: tests, old devices). */
export function instantReplies(): boolean {
  return typeof window.matchMedia !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches
}
