// "أراضي" (batch L1): the lands page (its own market, by use and utilities, the price per m²) and a plot's page (its
// facts, its block, no rooms, no building progress and no plans).
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { UnitFilters } from '@/lib/api'
import { renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { card, FILTERS, page, profile } from '@/test/units'

const LAND = {
  land_use: 'residential',
  land_use_ar: 'سكني',
  build_ratio_pct: 60,
  floors_above_ground: 4,
  frontage_m: 20,
  street_width_m: 15,
  facades: 2,
  utilities: 'full',
  utilities_ar: 'مرافق كاملة',
  papers: 'registered',
  papers_ar: 'مسجلة',
}
const PLOT = card({
  code: 'MG-001',
  url: '/units/MG-001',
  type_ar: 'قطعة أرض',
  area_m2: 600,
  garden_m2: 0,
  bedrooms: 0,
  bathrooms: 0,
  phase_ar: 'المشروع',
  price_egp: 5_400_000,
  was_price_egp: null,
  offer_pct: null,
  delivery: '2026-01-01',
  project: 'MG',
  project_ar: 'أرض الجامعة',
  place_ar: 'المنصورة، الدقهلية',
  governorate: 'dakahlia',
  market: 'land',
  land: LAND,
})
const LAND_FILTERS: UnitFilters = {
  ...FILTERS,
  total: 1,
  phases: [],
  price: { min: 3_000_000, max: 9_000_000 },
  market: 'land',
  land_uses: [
    { value: 'residential', label: 'سكني', count: 1 },
    { value: 'commercial', label: 'تجاري', count: 1 },
  ],
  utilities: [{ value: 'full', label: 'مرافق كاملة', count: 2 }],
}

describe('أراضي', () => {
  it('the lands page asks for plots only, with the price per m² and the plot filters', async () => {
    const asked: URLSearchParams[] = []
    const { router, user } = renderApp('/lands', {
      handlers: [
        http.get(`${API}/units/filters`, ({ request }) => HttpResponse.json(new URL(request.url).searchParams.get('market') === 'land' ? LAND_FILTERS : FILTERS)),
        http.get(`${API}/units`, ({ request }) => {
          asked.push(new URL(request.url).searchParams)
          return HttpResponse.json(page([PLOT], { total: 1, pages: 1 }))
        }),
      ],
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'أراضي للبيع' })).toBeInTheDocument()
    const plot = await screen.findByRole('link', { name: /قطعة أرض 600 م²، أرض الجامعة، كود MG-001/ })
    expect(plot).toHaveTextContent('5,400,000 ج.م')
    expect(plot).toHaveTextContent('9,000 ج.م للمتر')
    expect(plot).toHaveTextContent('ناصية')
    expect(plot).toHaveTextContent('سكني · مرافق كاملة')
    expect(asked[0]?.get('market')).toBe('land')
    expect(screen.queryByRole('group', { name: 'نوع الوحدة' })).not.toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'الدور' })).not.toBeInTheDocument()

    await user.click(within(screen.getByRole('group', { name: 'الاستخدام' })).getByRole('button', { name: /تجاري/ }))
    await user.click(within(screen.getByRole('group', { name: 'المرافق' })).getByRole('button', { name: /مرافق كاملة/ }))
    expect(router.state.location.search).toBe('?land_use=commercial&utilities=full')
    await screen.findByRole('button', { name: 'شيل فلتر تجاري' })
    expect(asked.at(-1)?.toString()).toBe('market=land&land_use=commercial&utilities=full&sort=price_asc&page=1')
  })

  it("a plot's page: its facts and block, its price per m², no rooms and no plans", async () => {
    renderApp('/units/MG-001', {
      as: SARA,
      handlers: [
        http.get(`${API}/units/:code`, () =>
          HttpResponse.json(profile({ card: PLOT, building: 'B12', project_ar: 'أرض الجامعة', location_ar: 'طريق جمصة، المنصورة', plans: [], similar_url: '/lands?project=MG' })),
        ),
      ],
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'قطعة أرض 600 م²' })).toBeInTheDocument()
    expect(screen.getByText(/في أرض الجامعة · بلوك B12 · كود/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'أرض الجامعة' })).toHaveAttribute('href', '/lands?project=MG')
    expect(screen.queryByText('الغرف / الحمامات')).not.toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(screen.getByText('أرضي + 4')).toBeInTheDocument()
    expect(screen.getByText('مسجلة')).toBeInTheDocument()
    const box = screen.getByRole('region', { name: 'السعر' })
    expect(box).toHaveTextContent('سعر القطعة')
    expect(box).toHaveTextContent('5,400,000 ج.م')
    expect(box).toHaveTextContent('9,000 ج.م')
    expect(box).not.toHaveTextContent('خطط السداد')
    const header = screen.getByRole('navigation', { name: 'أقسام الموقع' })
    await waitFor(() => expect(within(header).getByRole('link', { name: 'أراضي' })).toHaveAttribute('aria-current', 'page'))
  })
})
