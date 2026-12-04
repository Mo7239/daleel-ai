import { describe, expect, it } from 'vitest'

import { grouped, groupOf } from './time'

const now = new Date(2026, 10, 22, 15, 0) // Sunday 22 Nov 2026, 3 pm local

describe('conversation groups', () => {
  it('today, yesterday, this week, older', () => {
    expect(groupOf(new Date(2026, 10, 22, 9).toISOString(), now)).toBe('النهارده')
    expect(groupOf(new Date(2026, 10, 21, 23).toISOString(), now)).toBe('امبارح')
    expect(groupOf(new Date(2026, 10, 18).toISOString(), now)).toBe('الأسبوع ده')
    expect(groupOf(new Date(2026, 9, 1).toISOString(), now)).toBe('أقدم')
  })

  it('keeps the order of the rows and drops empty groups', () => {
    const rows = [
      { id: 'a', title: 'a', last_message_at: new Date(2026, 10, 22, 9).toISOString() },
      { id: 'b', title: 'b', last_message_at: new Date(2026, 9, 1).toISOString() },
    ]
    expect(grouped(rows, now).map(([g, items]) => [g, items.map((r) => r.id)])).toEqual([
      ['النهارده', ['a']],
      ['أقدم', ['b']],
    ])
  })
})
