import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { TrackEvent } from '@/lib/api'

import { EventQueue } from './queue'

const seen = (code: string, surface: TrackEvent['surface'] = 'home:for_you'): TrackEvent => ({ kind: 'impression', unit_code: code, surface, position: 0 })

function queue(opts = {}) {
  const sent: { events: TrackEvent[]; keepalive: boolean }[] = []
  const q = new EventQueue(async (events, keepalive) => void sent.push({ events, keepalive }), opts)
  q.setEnabled(true)
  return { q, sent }
}

describe('EventQueue', () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it('sends a batch every 5 seconds, not one request per event', async () => {
    const { q, sent } = queue()
    q.add(seen('A-019'))
    q.add({ kind: 'click', unit_code: 'A-019', surface: 'home:for_you', position: 0 })
    expect(sent).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(5000)
    expect(sent).toEqual([{ events: [seen('A-019'), { kind: 'click', unit_code: 'A-019', surface: 'home:for_you', position: 0 }], keepalive: false }])
  })

  it('a card seen twice on the same page counts once; on a new page it counts again', async () => {
    const { q } = queue()
    q.add(seen('A-019'))
    q.add(seen('A-019'))
    q.add(seen('A-019', 'similar')) // another row: another impression
    expect(q.pending).toBe(2)
    q.newPage()
    q.add(seen('A-019'))
    expect(q.pending).toBe(3)
  })

  it('20 waiting go at once; more than 50 go in several requests', async () => {
    const { q, sent } = queue()
    for (let i = 0; i < 20; i++) q.add({ kind: 'click', unit_code: `A-${i}` })
    await vi.advanceTimersByTimeAsync(0)
    expect(sent).toHaveLength(1)
    const big = queue({ flushAt: 1000 })
    for (let i = 0; i < 120; i++) big.q.add({ kind: 'click', unit_code: `B-${i}` })
    await big.q.flush(true)
    expect(big.sent.map((s) => [s.events.length, s.keepalive])).toEqual([[50, true], [50, true], [20, true]])
  })

  it('a visitor records nothing, signing out forgets what waited, a failed send is dropped quietly', async () => {
    const { q, sent } = queue()
    q.setEnabled(false)
    q.add(seen('A-019'))
    expect(q.pending).toBe(0)
    q.setEnabled(true)
    q.add(seen('A-019'))
    q.setEnabled(false)
    await vi.advanceTimersByTimeAsync(6000)
    expect(sent).toHaveLength(0)

    const failing = new EventQueue(() => Promise.reject(new Error('offline')))
    failing.setEnabled(true)
    failing.add(seen('A-019'))
    await expect(failing.flush()).resolves.toBeUndefined()
    expect(failing.pending).toBe(0)
  })
})
