// "إيجار" (batch R1): the header's sections, the rent page (its own market, a monthly price, the furnishing, where),
// and a flat for rent's page (its terms, "متاحة من", no building progress and no payment plans).
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { UnitFilters } from '@/lib/api'
import { renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { card, FILTERS, page, profile } from '@/test/units'

const RENT_TERMS = { deposit_egp: 17_000, min_months: 12, furnishing: 'furnished', furnishing_ar: 'مفروشة' }
const FLAT = card({
  code: 'RH-001',
  url: '/units/RH-001',
  type_ar: 'شقة غرفتين',
  garden_m2: 0,
  phase_ar: 'المشروع',
  price_egp: 8_500,
  was_price_egp: null,
  offer_pct: null,
  delivery: '2026-01-01',
  project: 'RH',
  project_ar: 'ريحانة',
  place_ar: 'المنصورة، الدقهلية',
  governorate: 'dakahlia',
  market: 'rent',
  rent: RENT_TERMS,
})
const RENT_FILTERS: UnitFilters = {
  ...FILTERS,
  total: 3,
  phases: [],
  price: { min: 7_000, max: 15_000 },
  market: 'rent',
  governorates: [
    { value: 'dakahlia', label: 'الدقهلية', count: 2 },
    { value: 'kafr_el_sheikh', label: 'كفر الشيخ', count: 1 },
  ],
  projects: [
    { value: 'RH', label: 'ريحانة', governorate: 'dakahlia', count: 2 },
    { value: 'DS', label: 'دسوق ريزيدنس', governorate: 'kafr_el_sheikh', count: 1 },
  ],
  furnishings: [
    { value: 'furnished', label: 'مفروشة', count: 2 },
    { value: 'unfurnished', label: 'فاضية', count: 1 },
  ],
}

describe('إيجار', () => {
  it('the header has its six sections in order', async () => {
    renderApp('/rent')
    const nav = await screen.findByRole('navigation', { name: 'أقسام الموقع' })
    expect(within(nav).getAllByRole('link').map((a) => a.textContent)).toEqual(['الوحدات', 'إيجار', 'أراضي', 'المشاريع', 'اسأل دليل', 'الدعم الفني'])
    expect(within(nav).getByRole('link', { name: 'إيجار' })).toHaveAttribute('aria-current', 'page')
  })

  it('the rent page asks for flats for rent only, with a monthly price and the rental filters', async () => {
    const asked: URLSearchParams[] = []
    const { router, user } = renderApp('/rent', {
      as: SARA,
      handlers: [
        http.get(`${API}/units/filters`, ({ request }) =>
          HttpResponse.json(new URL(request.url).searchParams.get('market') === 'rent' ? RENT_FILTERS : FILTERS),
        ),
        http.get(`${API}/units`, ({ request }) => {
          asked.push(new URL(request.url).searchParams)
          return HttpResponse.json(page([FLAT], { total: 3, pages: 1 }))
        }),
      ],
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'شقق للإيجار' })).toBeInTheDocument()
    const flat = await screen.findByRole('link', { name: /للإيجار، ريحانة، كود RH-001/ })
    expect(flat).toHaveTextContent('8,500 ج.م / شهر')
    expect(flat).toHaveTextContent('مفروشة')
    expect(flat).toHaveTextContent('متاحة دلوقتي')
    expect(flat).toHaveTextContent('المنصورة، الدقهلية')
    expect(asked[0]?.get('market')).toBe('rent')
    expect(asked[0]?.get('sort')).toBe('price_asc') // a signed-in customer still gets the cheapest first here
    expect(screen.queryByRole('option', { name: 'الأنسب ليك' })).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'المرحلة' })).not.toBeInTheDocument()

    expect(within(screen.getByRole('group', { name: 'المشروع' })).getByRole('button', { name: /دسوق/ })).toBeInTheDocument()
    await user.click(within(screen.getByRole('group', { name: 'المحافظة' })).getByRole('button', { name: /الدقهلية/ }))
    expect(screen.queryByRole('group', { name: 'المشروع' })).not.toBeInTheDocument() // one project left there: nothing to choose
    await user.click(within(screen.getByRole('group', { name: 'الفرش' })).getByRole('button', { name: /مفروشة/ }))
    expect(router.state.location.search).toBe('?governorate=dakahlia&furnishing=furnished')
    await screen.findByRole('button', { name: 'شيل فلتر مفروشة' })
    expect(asked.at(-1)?.toString()).toBe('market=rent&governorate=dakahlia&furnishing=furnished&sort=price_asc&page=1')
  })

  it("a flat for rent's page: its terms, a monthly rent, no building progress and no plans", async () => {
    renderApp('/units/RH-001', {
      as: SARA,
      handlers: [
        http.get(`${API}/units/:code`, () =>
          HttpResponse.json(profile({ card: FLAT, project_ar: 'ريحانة', location_ar: 'حي الجامعة، المنصورة', plans: [], similar_url: '/rent?type=apartment_2br&project=RH' })),
        ),
      ],
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'شقة غرفتين' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'مكانك في الموقع' })).toHaveTextContent('إيجار')
    expect(screen.getByRole('link', { name: 'ريحانة' })).toHaveAttribute('href', '/rent?project=RH')
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    const box = screen.getByRole('region', { name: 'السعر' })
    expect(box).toHaveTextContent('الإيجار الشهري')
    expect(box).toHaveTextContent('8,500 ج.م / شهر')
    expect(box).toHaveTextContent('17,000 ج.م')
    expect(box).toHaveTextContent('12 شهر')
    expect(box).not.toHaveTextContent('خطط السداد')
    expect(screen.getByText('متاحة من')).toBeInTheDocument()
    const header = screen.getByRole('navigation', { name: 'أقسام الموقع' })
    await waitFor(() => expect(within(header).getByRole('link', { name: 'إيجار' })).toHaveAttribute('aria-current', 'page'))
    expect(within(header).getByRole('link', { name: 'الوحدات' })).not.toHaveAttribute('aria-current')
  })
})
