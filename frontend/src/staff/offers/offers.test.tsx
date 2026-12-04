// "العروض": composing an offer (the live review: units, prices, every recipient with the recent ones marked, one
// taken off, the email itself), a staff member sending it to the admins, an admin's final review, and an admin
// approving one from the list.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { OfferDetail, OfferReview } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const review = (removed: string[] = [], live = false): OfferReview => ({
  kind: 'discount',
  kind_ar: 'خصم لفترة',
  title: 'خصم عمارة A',
  audience: 'all',
  audience_ar: 'كل العملاء الموافقين على الرسايل',
  lines: [{ code: 'A-019', type_ar: 'شقة 3 غرف', price: 9_581_000, offer_price: 9_102_000, price_ar: '9,581,000', offer_price_ar: '9,102,000', problem: null }],
  starts_ar: 'النهارده',
  ends_ar: '31 يناير 2027',
  discount_ar: '5%',
  plan_ar: null,
  recipients: [
    { id: 'c1', name: 'أحمد السيد', channel: 'email', channel_ar: 'إيميل', goes_now: true, recent_ar: null, removed: removed.includes('c1') },
    { id: 'c2', name: 'سارة فؤاد', channel: 'email', channel_ar: 'إيميل', goes_now: true, recent_ar: 'اتبعتله عرض امبارح', removed: removed.includes('c2') },
  ],
  counts: { all: 2 - removed.length, email: 2 - removed.length, waiting: 0, recent: removed.includes('c2') ? 0 : 1, removed: removed.length },
  audience_sizes: { all: 2, favorites: 1, matching: 0 },
  email_subject: 'عرض لفترة محدودة',
  email_html: '<p>خصم 5%</p>',
  goes_live_now: live,
  problems: [],
  warnings: [],
})
const detail = (over: Partial<OfferDetail> = {}): OfferDetail => ({
  code: 'OF-4QT2',
  title: 'خصم عمارة A',
  kind: 'discount',
  kind_ar: 'خصم لفترة',
  status: 'pending',
  status_ar: 'مستني موافقة',
  summary_ar: 'خصم 5% · وحدة · لحد 31 يناير 2027',
  audience_ar: 'كل العملاء الموافقين على الرسايل',
  starts_ar: '28 نوفمبر 2026',
  ends_ar: '31 يناير 2027',
  lines: review().lines,
  stats: { queued: 1, sent: 0, waiting_channel: 0, failed: 0, removed: 1, no_consent: 0, clicked: 0 },
  requested_by: 'نور حسن',
  created_ar: 'النهارده',
  decided_by: null,
  decided_ar: null,
  decision_note: null,
  self_approved: false,
  stopped_by: null,
  stopped_ar: null,
  can_decide: false,
  can_cancel: true,
  can_stop: false,
  ...over,
})
const units = http.get(`${API}/staff/units`, () =>
  HttpResponse.json({ rows: [{ code: 'A-019', cover: null, type_ar: 'شقة 3 غرف', building: 'A', floor: 4, area_m2: 173, view_ar: 'حديقة', status: 'available', status_ar: 'متاحة', listed: true, photos: 6, has_video: true, favorites: 2, upcoming: 0, price_ar: '9,581,000' }], total: 1, page: 1, pages: 1, counts: { all: 1, available: 1, reserved: 0, sold: 0 } }),
)
const plans = http.get(`${API}/staff/offers/plans`, () => HttpResponse.json([]))

describe('العروض', () => {
  it('a staff member composes an offer, takes one customer off and sends it to the admins', async () => {
    const drafts: Record<string, unknown>[] = []
    let sent: Record<string, unknown> = {}
    const { user } = renderStaff('/offers/new', {
      as: SALES,
      handlers: [
        units,
        plans,
        http.post(`${API}/staff/offers/preview`, async ({ request }) => {
          const d = (await request.json()) as { removed: string[] }
          drafts.push(d)
          return HttpResponse.json(review(d.removed))
        }),
        http.post(`${API}/staff/offers`, async ({ request }) => ((sent = (await request.json()) as Record<string, unknown>), HttpResponse.json(detail(), { status: 201 }))),
        http.get(`${API}/staff/offers`, () => HttpResponse.json({ rows: [], total: 0, page: 1, pages: 1, pending: 1 })),
        http.get(`${API}/staff/offers/OF-4QT2`, () => HttpResponse.json(detail())),
      ],
    })
    await user.type(await screen.findByLabelText(/اسم العرض/), 'خصم عمارة A')
    await user.type(screen.getByLabelText('ضيف وحدة'), 'A-0')
    await user.click(await screen.findByRole('button', { name: /A-019/ }))
    await user.type(screen.getByLabelText(/نسبة الخصم/), '5')
    await user.type(screen.getByLabelText('لحد'), '2027-01-31')
    const list = await screen.findByRole('region', { name: 'هيوصل لمين' })
    expect(within(list).getByText('اتبعتله عرض امبارح')).toBeInTheDocument()
    expect(screen.getByTitle('شكل الإيميل')).toHaveAttribute('srcdoc', '<p>خصم 5%</p>')
    const sara = within(list).getByText('سارة فؤاد').closest('li')!
    await user.click(within(sara).getByRole('button', { name: 'شيل' }))
    expect(await within(list).findByText('هيوصل لـ 1 عميل')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'ابعته للأدمن' }))
    await screen.findByRole('region', { name: 'العرض' })
    expect(sent).toMatchObject({ kind: 'discount', title: 'خصم عمارة A', unit_codes: ['A-019'], discount_pct: '5', ends_on: '2027-01-31', audience: 'all', removed: ['c2'], confirmed: false })
  })

  it('an admin sees the whole offer once more before it goes out', async () => {
    let sent: Record<string, unknown> = {}
    const { user } = renderStaff('/offers/new', {
      as: ADMIN,
      handlers: [
        units,
        plans,
        http.post(`${API}/staff/offers/preview`, () => HttpResponse.json(review([], true))),
        http.post(`${API}/staff/offers`, async ({ request }) => ((sent = (await request.json()) as Record<string, unknown>), HttpResponse.json(detail({ status: 'live', status_ar: 'شغال', can_cancel: false }), { status: 201 }))),
        http.get(`${API}/staff/offers`, () => HttpResponse.json({ rows: [], total: 0, page: 1, pages: 1, pending: 0 })),
        http.get(`${API}/staff/offers/OF-4QT2`, () => HttpResponse.json(detail({ status: 'live', status_ar: 'شغال' }))),
      ],
    })
    await user.type(await screen.findByLabelText(/اسم العرض/), 'خصم عمارة A')
    await user.type(screen.getByLabelText('ضيف وحدة'), 'A-0')
    await user.click(await screen.findByRole('button', { name: /A-019/ }))
    await user.type(screen.getByLabelText(/نسبة الخصم/), '5')
    await user.type(screen.getByLabelText('لحد'), '2027-01-31')
    await screen.findByRole('region', { name: 'هيوصل لمين' })
    await user.click(screen.getByRole('button', { name: 'راجع قبل ما تبعت' }))
    const dialog = screen.getByRole('dialog', { name: 'راجع قبل ما تبعت' })
    expect(within(dialog).getByText('9,102,000')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'أكّد وابعت' }))
    await screen.findByRole('region', { name: 'العرض' })
    expect(sent).toMatchObject({ confirmed: true })
  })

  it('an admin approves a waiting offer from the list', async () => {
    let approved = false
    const { user } = renderStaff('/offers?tab=pending', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/offers`, () => HttpResponse.json({ rows: [{ code: 'OF-4QT2', title: 'خصم عمارة A', kind_ar: 'خصم لفترة', status: approved ? 'live' : 'pending', status_ar: approved ? 'شغال' : 'مستني موافقة', summary_ar: 'خصم 5% · وحدة', reach_ar: 'هيتبعت لـ 1 عميل', created_ar: 'النهارده' }], total: 1, page: 1, pages: 1, pending: approved ? 0 : 1 })),
        http.get(`${API}/staff/offers/OF-4QT2`, () => HttpResponse.json(approved ? detail({ status: 'live', status_ar: 'شغال', can_stop: true, can_cancel: false, decided_by: 'محمد واصف', decided_ar: 'دلوقتي', stats: { ...detail().stats, sent: 1, queued: 0 } }) : detail({ can_decide: true, can_cancel: false }))),
        http.post(`${API}/staff/offers/OF-4QT2/approve`, () => {
          approved = true
          return HttpResponse.json(detail({ status: 'live', status_ar: 'شغال', can_stop: true, can_cancel: false, decided_by: 'محمد واصف', decided_ar: 'دلوقتي' }))
        }),
      ],
    })
    const panel = await screen.findByRole('region', { name: 'العرض' })
    await user.click(within(panel).getByRole('button', { name: 'وافق وابعته' }))
    expect(await within(panel).findByRole('button', { name: /وقّف العرض دلوقتي/ })).toBeInTheDocument()
    expect(within(panel).getByText(/وافق عليه محمد واصف/)).toBeInTheDocument()
  })
})
