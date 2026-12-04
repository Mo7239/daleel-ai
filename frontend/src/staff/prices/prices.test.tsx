// "الأسعار": the board with its warnings, preparing a change (two forms, then the API's review) — a staff member's
// goes to the admins, an admin's is published with "أكّد ونزّل" — and an admin approving or rejecting a request.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { PriceBoardRow, PriceRequest, PriceReview } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const row = (code: string, price: number, over: Partial<PriceBoardRow> = {}): PriceBoardRow => ({
  code,
  type_ar: 'شقة 3 غرف',
  building: 'A',
  area_m2: 150,
  price,
  price_ar: price.toLocaleString('en-US'),
  per_m2_ar: '60,000',
  until_ar: '31 ديسمبر 2026',
  open_ended: false,
  expiring: false,
  conflict: false,
  listed: true,
  pending: null,
  ...over,
})
const ROWS = [row('A-019', 9_125_000, { expiring: true }), row('A-025', 8_515_000), row('A-031', 6_535_000, { pending: { code: 'PR-AAAA', new_price_ar: '6,860,000' } })]
const board = { project: 'DALEEL', project_ar: 'دليل', market: 'sale', rows: ROWS, total: 3, page: 1, pages: 1, counts: { all: 3, expiring: 1, pending: 1, unpriced: 0, conflict: 0 } }
const line = (code: string, old: number, now: number) => ({ code, type_ar: 'شقة 3 غرف', old, old_ar: old.toLocaleString('en-US'), new: now, new_ar: now.toLocaleString('en-US'), diff_pct: 5, favorites: 2, upcoming: 0, warnings: [], problem: null })
const review = (live: boolean): PriceReview => ({
  method: 'percent',
  method_ar: 'بنسبة',
  lines: [line('A-019', 9_125_000, 9_581_000), line('A-025', 8_515_000, 8_941_000)],
  starts_on: '2026-11-28',
  starts_ar: 'النهارده',
  valid_until: null,
  validity_ar: 'مفتوحة',
  reason: 'زيادة الحديد',
  goes_live_now: live,
  problems: [],
  warnings: [],
})
const request = (over: Partial<PriceRequest> = {}): PriceRequest => ({
  code: 'PR-7K2Q',
  method: 'percent',
  method_ar: 'بنسبة',
  summary_ar: 'وحدتين · +5%',
  status: 'pending',
  status_ar: 'مستني موافقة',
  reason: 'زيادة الحديد',
  starts_ar: 'النهارده',
  validity_ar: 'مفتوحة',
  requested_by: 'نور حسن',
  created_ar: 'السبت 28 نوفمبر',
  decided_by: null,
  decided_ar: null,
  decision_note: null,
  self_approved: false,
  version: null,
  lines: review(false).lines,
  can_decide: false,
  can_cancel: true,
  ...over,
})

describe('الأسعار', () => {
  it('a staff member picks units, prepares +5%, reviews it and sends it to the admins', async () => {
    const sent: unknown[] = []
    const { user } = renderStaff('/prices', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json({ buildings: [], types: [], views: [], finishings: [], max_photos: 6, max_image_mb: 15, max_video_mb: 300 })),
        http.get(`${API}/staff/prices`, () => HttpResponse.json(board)),
        http.post(`${API}/staff/prices/preview`, async ({ request: r }) => (sent.push(await r.json()), HttpResponse.json(review(false)))),
        http.post(`${API}/staff/prices/requests`, async ({ request: r }) => (sent.push(await r.json()), HttpResponse.json(request(), { status: 201 }))),
      ],
    })
    expect(await screen.findByText(/فيه وحدة سعرها بيخلص/)).toBeInTheDocument()
    expect(screen.getByLabelText('اختار A-031')).toBeDisabled() // a request already waits for it
    await user.click(screen.getByLabelText('اختار A-019'))
    await user.click(screen.getByLabelText('اختار A-025'))
    await user.click(screen.getByRole('button', { name: 'جهّز تعديل سعر' }))
    const dialog = screen.getByRole('dialog', { name: 'تعديل سعر 2 وحدات' })
    expect(within(dialog).getByRole('button', { name: 'راجع' })).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/النسبة/), '5')
    await user.type(within(dialog).getByLabelText(/السبب/), 'زيادة الحديد')
    await user.click(within(dialog).getByRole('button', { name: 'راجع' }))
    const check = await screen.findByRole('dialog', { name: 'راجع قبل ما تبعت' })
    expect(within(check).getByText('9,581,000')).toBeInTheDocument()
    expect(within(check).getByText('لما أدمن يوافق')).toBeInTheDocument()
    await user.click(within(check).getByRole('button', { name: 'ابعته للأدمن' }))
    expect(await screen.findByRole('status')).toHaveTextContent('اتبعت للأدمن (PR-7K2Q)')
    expect(sent[0]).toEqual({ method: 'percent', unit_codes: ['A-019', 'A-025'], percent: '5', starts_on: null, valid_until: null, reason: 'زيادة الحديد' })
    expect(sent[1]).toMatchObject({ confirmed: false })
  })

  it('an admin publishes a price per unit after the final review, with an end date', async () => {
    let sent: Record<string, unknown> = {}
    const { user } = renderStaff('/prices', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json({ buildings: [], types: [], views: [], finishings: [], max_photos: 6, max_image_mb: 15, max_video_mb: 300 })),
        http.get(`${API}/staff/prices`, () => HttpResponse.json(board)),
        http.post(`${API}/staff/prices/preview`, () => HttpResponse.json(review(true))),
        http.post(`${API}/staff/prices/requests`, async ({ request: r }) => {
          sent = (await r.json()) as Record<string, unknown>
          return HttpResponse.json(request({ status: 'approved', status_ar: 'اتوافق عليه', self_approved: true }), { status: 201 })
        }),
      ],
    })
    await user.click(await screen.findByLabelText('اختار A-025'))
    await user.click(screen.getByRole('button', { name: 'جهّز تعديل سعر' }))
    await user.click(screen.getByRole('tab', { name: 'سعر لكل وحدة' }))
    const price = screen.getByLabelText('A-025')
    await user.clear(price)
    await user.type(price, '9000000')
    await user.click(screen.getByRole('button', { name: 'لحد تاريخ' }))
    await user.clear(screen.getByLabelText('لحد'))
    await user.type(screen.getByLabelText('لحد'), '2027-03-31')
    await user.type(screen.getByLabelText(/السبب/), 'سعر السوق')
    await user.click(screen.getByRole('button', { name: 'راجع' }))
    await user.click(await screen.findByRole('button', { name: 'أكّد ونزّل' }))
    expect(await screen.findByRole('status')).toHaveTextContent('اتنزّل (PR-7K2Q)')
    expect(sent).toEqual({ method: 'fixed', prices: { 'A-025': 9000000 }, starts_on: null, valid_until: '2027-03-31', reason: 'سعر السوق', confirmed: true })
  })

  it("a rent project's board: one project at a time, monthly rents and no price per m²", async () => {
    const asked: string[] = []
    const rentBoard = { ...board, project: 'RH', project_ar: 'ريحانة', market: 'rent', rows: [row('RH-001', 8500, { per_m2_ar: null })], total: 1 }
    const { user } = renderStaff('/prices', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () =>
          HttpResponse.json([
            { code: 'DALEEL', name: 'دليل', market: 'sale', market_ar: 'تمليك', place_ar: 'القاهرة · القاهرة الجديدة', ready: true, takes_listings: true, why_not_ar: null, main: true },
            { code: 'RH', name: 'ريحانة', market: 'rent', market_ar: 'إيجار', place_ar: 'الدقهلية · المنصورة', ready: true, takes_listings: true, why_not_ar: null, main: false },
          ]),
        ),
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json({ buildings: [], types: [], views: [], finishings: [], furnishings: [], max_photos: 6, max_image_mb: 15, max_video_mb: 300 })),
        http.get(`${API}/staff/prices`, ({ request }) => {
          const p = new URL(request.url).searchParams.get('project')
          asked.push(p ?? '')
          return HttpResponse.json(p === 'RH' ? rentBoard : board)
        }),
      ],
    })
    expect(await screen.findByRole('columnheader', { name: 'سعر المتر' })).toBeInTheDocument()
    await user.selectOptions(await screen.findByLabelText('المشروع'), 'RH')
    expect(await screen.findByRole('columnheader', { name: 'الإيجار الشهري' })).toBeInTheDocument()
    expect(screen.queryByRole('columnheader', { name: 'سعر المتر' })).not.toBeInTheDocument()
    expect(screen.getByText('8,500')).toBeInTheDocument()
    expect(asked).toContain('RH')
  })

  it('an admin approves a waiting request from the requests tab', async () => {
    let decided = false
    const { user } = renderStaff('/prices?tab=requests', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json({ buildings: [], types: [], views: [], finishings: [], max_photos: 6, max_image_mb: 15, max_video_mb: 300 })),
        http.get(`${API}/staff/prices/requests`, () => HttpResponse.json({ rows: decided ? [] : [{ code: 'PR-7K2Q', summary_ar: 'وحدتين · +5%', status: 'pending', status_ar: 'مستني موافقة', requested_by: 'نور حسن', created_ar: 'امبارح' }], total: 1, page: 1, pages: 1, pending: decided ? 0 : 1 })),
        http.get(`${API}/staff/prices/requests/PR-7K2Q`, () => HttpResponse.json(request({ can_decide: !decided, can_cancel: false, ...(decided ? { status: 'approved', status_ar: 'اتوافق عليه', decided_by: 'محمد واصف', decided_ar: 'دلوقتي', version: 'v3' } : {}) }))),
        http.post(`${API}/staff/prices/requests/PR-7K2Q/approve`, () => {
          decided = true
          return HttpResponse.json(request({ status: 'approved', status_ar: 'اتوافق عليه', decided_by: 'محمد واصف', decided_ar: 'دلوقتي', version: 'v3', can_decide: false, can_cancel: false }))
        }),
      ],
    })
    const panel = await screen.findByRole('region', { name: 'الطلب' })
    expect(await within(panel).findByText('السبب:')).toBeInTheDocument()
    await user.click(within(panel).getByRole('button', { name: 'وافق' }))
    expect(await within(panel).findByText(/وافق عليه محمد واصف/)).toHaveTextContent('قايمة v3')
  })
})
