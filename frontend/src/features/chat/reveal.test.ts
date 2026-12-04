import { describe, expect, it } from 'vitest'

import { MAX_MS, revealRate, shownChars } from './reveal'

describe('reveal', () => {
  it('short replies type at 60 a second; long ones never take more than 2.5 s', () => {
    expect(shownChars(120, 1000)).toBe(60)
    expect(shownChars(120, 5000)).toBe(120)
    expect(shownChars(3000, MAX_MS)).toBe(3000)
    expect(revealRate(3000)).toBeGreaterThan(60 / 1000) // per millisecond
    expect(shownChars(10, 0)).toBe(0)
  })
})
