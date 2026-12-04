// Recommendations on the units pages (batch R2): "الأنسب ليك" on the list, "وحدات شبيهة" on a unit, and what is recorded.
import { act, screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { TrackEvent } from '@/lib/api'
import { renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { B104, card, page } from '@/test/units'

/** /units answers, recording each query; with sort=for_you the cards come back with their reasons. */
function listing() {
  const asked: URLSearchParams[] = []
  const handler = http.get(`${API}/units`, ({ request }) => {
    const params = new URL(request.url).searchParams
    asked.push(params)
    const forYou = params.get('sort') === 'for_you'
    return HttpResponse.json({
      ...page(forYou ? [B104, card()] : [card(), B104]),
      reasons: forYou ? { 'B-104': 'شقة 3 غرف في حدود ميزانيتك' } : {},
    })
  })
  return { asked, handler }
}

/** Every event the page sent to POST /me/events. */
function events() {
  const got: TrackEvent[] = []
  const handler = http.post(`${API}/me/events`, async ({ request }) => {
    got.push(...((await request.json()) as { events: TrackEvent[] }).events)
    return HttpResponse.json({ recorded: 1 })
  })
  return { got, handler }
}

function hideTab() {
  Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true })
  act(() => void document.dispatchEvent(new Event('visibilitychange')))
}

afterEach(() => {
  Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
})

describe('"الأنسب ليك" on the units page', () => {
  it('is the default for a customer: the same units in their order, each with its reason', async () => {
    const { asked, handler } = listing()
    renderApp('/units', { as: SARA, handlers: [handler] })
    const cards = await screen.findAllByRole('link', { name: /كود/ })
    expect(cards.map((c) => c.getAttribute('href'))).toEqual(['/units/B-104', '/units/A-019'])
    expect(screen.getByText('شقة 3 غرف في حدود ميزانيتك')).toBeInTheDocument()
    expect(asked.map((p) => p.get('sort'))).toEqual(['for_you']) // asked once, after knowing who looks
    const sort = screen.getAllByRole('combobox', { name: 'ترتيب حسب' })[0]!
    expect(sort).toHaveValue('for_you')
    expect(within(sort).getByRole('option', { name: 'الأنسب ليك' })).toBeInTheDocument()
  })

  it('a visitor has no such sort: a shared link with it reads as the cheapest first', async () => {
    const { asked, handler } = listing()
    renderApp('/units?sort=for_you', { handlers: [handler] })
    await screen.findAllByRole('link', { name: /كود/ })
    expect(asked.map((p) => p.get('sort'))).toEqual(['price_asc'])
    const sort = screen.getAllByRole('combobox', { name: 'ترتيب حسب' })[0]!
    expect(within(sort).queryByRole('option', { name: 'الأنسب ليك' })).toBeNull()
    expect(screen.queryByText('شقة 3 غرف في حدود ميزانيتك')).toBeNull()
  })

  it("the filters a customer settles on are recorded (a visitor's never are)", async () => {
    const { handler } = listing()
    const sent = events()
    renderApp('/units?type=apartment_3br&price_max=9500000&garden=1', { as: SARA, handlers: [handler, sent.handler] })
    await screen.findAllByRole('link', { name: /كود/ })
    await new Promise((r) => setTimeout(r, 1600)) // 1.5 s without a change = one choice
    hideTab() // the tab is hidden: what waits is sent now
    await vi.waitFor(() => expect(sent.got.length).toBeGreaterThan(0))
    expect(sent.got).toContainEqual({
      kind: 'filter',
      surface: 'units',
      filters: { type: ['apartment_3br'], sort: 'for_you', price_max: 9500000, garden: true },
    })
  })
})

describe('a unit page', () => {
  it('shows "وحدات شبيهة" with why each one, and records "مشاركة"', async () => {
    const sent = events()
    const similar = http.get(`${API}/units/:code/similar`, () =>
      HttpResponse.json({
        cards: [
          { card: B104, reason_ar: 'أرخص بـ 1.5 مليون', reasons_ar: ['أرخص بـ 1.5 مليون'], score: 92 },
          { card: card({ code: 'A-021', url: '/units/A-021' }), reason_ar: 'بنفس السعر تقريبًا', reasons_ar: [], score: 90 },
        ],
      }),
    )
    const { user } = renderApp('/units/A-019', { as: SARA, handlers: [similar, sent.handler] })
    vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    const row = await screen.findByRole('list', { name: 'وحدات شبيهة' })
    expect(within(row).getByText('أرخص بـ 1.5 مليون')).toBeInTheDocument()
    expect(within(row).getByRole('link', { name: /كود A-021/ })).toHaveAttribute('href', '/units/A-021')

    await user.click(screen.getByRole('button', { name: 'مشاركة' }))
    hideTab()
    await vi.waitFor(() => expect(sent.got).toContainEqual({ kind: 'share', unit_code: 'A-019', surface: 'unit' }))
  })

  it('a unit with nothing like it has no such section', async () => {
    renderApp('/units/A-019', { as: SARA })
    expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'وحدات شبيهة' })).toBeNull()
  })
})
