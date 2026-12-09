// "المؤشرات": the headlines with where to act, the 8 numbers with their change, the sections drawn from what the API
// sent, a chart's numbers as a table, the period and the demo switch sent to the API, and admins only.
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { Insights, InsightsPeriod } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const days = ['2026-12-02', '2026-12-03', '2026-12-04', '2026-12-05', '2026-12-06', '2026-12-07', '2026-12-08']
const line = (values: Record<string, number[]>) => days.map((day, i) => ({ day, values: Object.fromEntries(Object.entries(values).map(([k, v]) => [k, v[i] ?? 0])) }))

const insights = (period: InsightsPeriod, demo = false): Insights => ({
  period,
  period_ar: period === '7d' ? 'آخر 7 أيام' : 'آخر 30 يوم',
  since: '2026-11-09T22:00:00Z',
  until: '2026-12-08T20:00:00Z',
  generated_at: '2026-12-08T20:00:00Z',
  demo,
  has_demo: true,
  kpis: [
    { key: 'sold', label_ar: 'المبيعات', value: 12, unit_ar: 'وحدة', money: false, delta_pct: 20, good_when_up: true, spark: [1, 2, 1, 3, 2, 1, 2], hint_ar: '4 محجوزة كمان' },
    { key: 'sales_value', label_ar: 'قيمة المبيعات', value: 98_500_000, unit_ar: null, money: true, delta_pct: -10, good_when_up: true, spark: [], hint_ar: null },
    { key: 'open_requests', label_ar: 'طلبات مفتوحة', value: 5, unit_ar: null, money: false, delta_pct: 25, good_when_up: false, spark: [], hint_ar: '2 متأخرة' },
  ],
  headlines: [
    { tone: 'watch', text_ar: 'طلبين عدّوا ميعادهم ومحدش استلمهم لسه.', link: '/requests', weight: 72 },
    { tone: 'good', text_ar: 'المبيعات زادت 20% عن الفترة اللي قبلها (12 وحدة مقابل 10).', link: null, weight: 59 },
  ],
  sales: {
    daily: line({ sold: [1, 2, 1, 3, 2, 1, 2], reserved: [0, 1, 0, 1, 1, 0, 1], value: [8e6, 16e6, 8e6, 25e6, 17e6, 8e6, 16.5e6] }),
    by_type: [{ key: 'apartment_3br', label_ar: 'شقة 3 غرف', count: 9, value: 72e6 }],
    by_phase: [{ key: 'DALEEL-P1', label_ar: 'دليل · المرحلة الأولى', total: 60, taken: 44, construction_pct: 100 }],
    sold_m2_egp: 52_000,
    available_m2_egp: 47_000,
    per_month: 6.5,
    months_left: 15.1,
  },
  inventory: {
    buildings: [{ key: 'DALEEL-A', label_ar: 'عمارة A', group_ar: 'دليل', available: 8, reserved: 4, sold: 28 }],
    markets: [{ key: 'sale', label_ar: 'تمليك', group_ar: '', available: 98, reserved: 21, sold: 81 }],
    available_value_egp: 652_000_000,
    price_updating: 6,
    price_requests_pending: 1,
    stale: [{ code: 'C-402', label_ar: 'C-402 · دوبلكس', days_listed: 95, views: 1 }],
  },
  customers: {
    funnel: {
      steps: [
        { key: 'signed_up', label_ar: 'سجّل', count: 100, value: 0 },
        { key: 'chatted', label_ar: 'كلم دليل', count: 70, value: 0 },
        { key: 'opened', label_ar: 'فتح وحدة', count: 64, value: 0 },
        { key: 'booked', label_ar: 'حجز معاينة', count: 12, value: 0 },
        { key: 'attended', label_ar: 'حضر', count: 9, value: 0 },
        { key: 'bought', label_ar: 'حجز أو اشترى', count: 3, value: 0 },
      ],
      worst_from: 'فتح وحدة',
      worst_to: 'حجز معاينة',
      worst_drop_pct: 81.3,
    },
    daily_new: line({ new: [10, 14, 12, 18, 15, 16, 15] }),
    channels: [{ key: 'web', label_ar: 'الموقع', count: 60, value: 0 }],
    demand_types: [{ key: 'townhouse', label_ar: 'تاون هاوس', demand: 31, supply: 4 }],
    demand_budgets: [{ key: '5000000', label_ar: '5 لـ 7 مليون', demand: 40, supply: 43 }],
    filters: [{ key: 'price_max', label_ar: 'أعلى سعر', count: 88, value: 0 }],
    top_units: [{ code: 'A-116', label_ar: 'A-116 · شقة 3 غرف', status: 'available', views: 40, favorites: 6, asks: 3, score: 70 }],
    cold_units: [{ code: 'A-001', label_ar: 'A-001 · شقة غرفتين', status: 'available', views: 0, favorites: 0, asks: 0, score: 0 }],
    hot: [{ customer_id: 'c-1', name: 'سلمى محمد', score: 11.5, signals_ar: ['عنده معاينة جاية', 'حفظ وحدتين في المفضلة'], last_seen: null }],
  },
  agent: {
    daily: line({ conversations: [5, 7, 6, 9, 8, 7, 9], messages: [30, 41, 33, 52, 47, 40, 55] }),
    conversations: 51,
    messages_per_conversation: 5.8,
    handoff_rate_pct: 14.2,
    reasons: [{ key: 'hot_lead', label_ar: 'عميل ساخن', count: 4, value: 57.1 }],
    tools: [{ key: 'بحث في الوحدات', label_ar: 'بحث في الوحدات', count: 140, value: 0 }],
    no_source: 2,
    led_to_viewing: 7,
    voice_messages: 3,
    median_reply_s: 3.4,
  },
  team: {
    open_requests: 5,
    late_requests: 2,
    median_claim_min: 12,
    closed: 20,
    agreed: 9,
    viewings: line({ attended: [1, 0, 2, 1, 1, 0, 2], no_show: [0, 1, 0, 0, 0, 1, 0] }),
    support_threads: 7,
    support_waiting: 1,
    support_first_reply_min: 4,
    offers_sent: 2,
    offer_recipients: 180,
    offer_clicks: 27,
    overdue_reminders: 3,
    leaders: [{ key: 's1', label_ar: 'نور حسن', count: 12, value: 0 }],
  },
})

describe('المؤشرات', () => {
  it('says what matters, shows every section, and asks again for another period or with the demo customers', async () => {
    const asked: string[] = []
    const { user } = renderStaff('/insights', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/insights`, ({ request }) => {
          const q = new URL(request.url).searchParams
          const p = (q.get('period') ?? '30d') as InsightsPeriod
          asked.push(`${p}${q.get('demo') ? '+demo' : ''}`)
          return HttpResponse.json(insights(p, q.get('demo') === 'true'))
        }),
      ],
    })
    const top = await screen.findByRole('region', { name: 'خلاصة الخلاصة' })
    expect(screen.getByRole('link', { name: 'المؤشرات' })).toHaveAttribute('href', '/insights') // in the admin's menu
    const urgent = within(top).getByRole('link', { name: /طلبين عدّوا ميعادهم/ })
    expect(urgent).toHaveAttribute('href', '/requests')
    expect(within(urgent).getByText('محتاج انتباه')).toBeInTheDocument()
    expect(within(top).getByText(/المبيعات زادت 20%/).closest('a')).toBeNull() // nothing to open

    const sold = screen.getByRole('article', { name: 'المبيعات' })
    expect(within(sold).getByText('12')).toBeInTheDocument()
    expect(within(sold).getByText('20% عن الفترة اللي قبلها')).toHaveClass('text-ok-text')
    expect(within(screen.getByRole('article', { name: 'قيمة المبيعات' })).getByText('98.5 مليون')).toBeInTheDocument()
    expect(within(screen.getByRole('article', { name: 'طلبات مفتوحة' })).getByText('25% عن الفترة اللي قبلها')).toHaveClass('text-late-text') // up is bad here

    expect(screen.getByText('أكبر وقعة: من "فتح وحدة" لـ "حجز معاينة" (81.3% مكمّلوش)')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'سلمى محمد' })).toHaveAttribute('href', '/customers/c-1')
    expect(screen.getByRole('img', { name: 'عمارة A: مباعة 28، محجوزة 4، متاحة 8' })).toBeInTheDocument()
    expect(screen.getByText('652 مليون')).toBeInTheDocument()
    expect(screen.getByText('15.1 شهر')).toBeInTheDocument()

    const daleel = screen.getByRole('region', { name: 'المحادثات والرسايل يوم بيوم' })
    await user.click(within(daleel).getByRole('button', { name: 'جدول' }))
    const today = within(daleel).getByText('8 ديسمبر').closest('tr')!
    expect(within(today).getByText('9')).toBeInTheDocument()
    expect(within(today).getByText('55')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '7 أيام' }))
    expect(await screen.findByText(/آخر 7 أيام/)).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'ضمّن العملاء التجريبيين' }))
    expect(await screen.findByText(/الأرقام دي فيها عملاء تجريبيين/)).toBeInTheDocument()
    expect(asked).toEqual(['30d', '7d', '7d+demo'])
  })

  it('is for admins only, and listed in their menu', async () => {
    const { router } = renderStaff('/insights', { as: { ...NOUR, must_change_password: false } })
    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
    expect(screen.queryByRole('link', { name: 'المؤشرات' })).toBeNull()
  })
})
