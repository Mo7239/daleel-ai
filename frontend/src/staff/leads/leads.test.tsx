// The lead score's screens (batch L3): the team's board shows every scored customer as a card with the score, the band
// and the reasons in plain sight; the tabs filter; the name opens the SHAP waterfall (the average lead, the biggest
// features with their values, the rest summed, the customer's own score); the admin's model page compares the model
// with the rule, activates a version and scores now; staff are kept out of it but see the board.
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { CustomerScore, LeadModelPage, ScoredLead } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const lead = (o: Partial<ScoredLead>): ScoredLead => ({
  lead_id: 'l1',
  customer_id: 'c1',
  name: 'سارة مصطفى',
  project_code: 'DALEEL',
  probability: 0.154,
  band: 'hot',
  band_ar: 'ساخن',
  reasons_for: ['حجز 5 معاينات', 'حفظ وحدتين في المفضلة'],
  reasons_against: ['آخر نشاط ليه من 14 يوم'],
  scored_at: new Date(Date.now() - 2 * 3600_000).toISOString(),
  version: 'ls-1',
  ...o,
})
const LEADS = [lead({}), lead({ lead_id: 'l2', customer_id: 'c2', name: 'كريم عادل', probability: 0.093, band: 'warm', band_ar: 'دافي', reasons_for: ['حجز معاينتين'], reasons_against: [] }), lead({ lead_id: 'l3', customer_id: 'c3', name: 'أحمد فؤاد', probability: 0.005, band: 'cold', band_ar: 'بارد', reasons_for: [], reasons_against: ['مبيفتحش العروض'] })]

const features = [
  { feature: 'viewings_booked', label_ar: 'معاينات حجزها', value: 5, contribution: 1.403 },
  { feature: 'days_since_signup', label_ar: 'أيام من التسجيل', value: 16.6, contribution: 0.517 },
  { feature: 'days_since_active', label_ar: 'أيام من آخر نشاط', value: 14.3, contribution: -0.296 },
  { feature: 'investor', label_ar: 'استثمار ولا سكن', value: null, contribution: 0.104 },
  ...Array.from({ length: 35 }, (_, i) => ({ feature: `f${i}`, label_ar: `ميزة ${i}`, value: 0, contribution: 0.01 })),
]
const STORY: CustomerScore = {
  leads: [{ latest: LEADS[0]!, history: [{ at: '2026-12-08T10:00:00Z', probability: 0.1, band: 'warm' }, { at: '2026-12-09T10:00:00Z', probability: 0.154, band: 'hot' }], explained: { probability: 0.154, bias: -4.013, raw_log_odds: -1.646, features } }],
}

const PAGE: LeadModelPage = {
  active: { version: 'ls-1', trained_at: '2026-12-09T04:40:00Z', active: true, fit_to_use: true, on_disk: true, model: null, rule: null },
  horizon_days: 30,
  data: { source: 'simulated market (seed 7)', customers: 12171, buyers: 1331, days: 270, rows: { train: 75354, tune: 20573, test: 28411 }, positives: { train: 3406, tune: 639, test: 711 } },
  compared: {
    rule: { pr_auc: 0.07, roc_auc: 0.66, recall_top10: 0.326, precision_top10: 0.082, brier: null },
    logistic: { pr_auc: 0.165, roc_auc: 0.839, recall_top10: 0.526, precision_top10: 0.132, brier: 0.0224 },
    model: { pr_auc: 0.178, roc_auc: 0.866, recall_top10: 0.561, precision_top10: 0.14, brier: 0.0221 },
    ceiling: { pr_auc: 0.365, roc_auc: 0.938, recall_top10: 0.752, precision_top10: 0.188, brier: 0.02 },
  },
  bands: [
    { band: 'hot', label_ar: 'ساخن', share: 0.027, buy_rate: 0.259, buyers_caught: 0.284 },
    { band: 'warm', label_ar: 'دافي', share: 0.139, buy_rate: 0.07, buyers_caught: 0.388 },
    { band: 'cold', label_ar: 'بارد', share: 0.833, buy_rate: 0.01, buyers_caught: 0.328 },
  ],
  rule_hot: { band: 'hot', label_ar: 'ساخن بالقاعدة', share: 0.149, buy_rate: 0.072, buyers_caught: 0.428 },
  calibration: [{ predicted: 0.01, observed: 0.007, n: 2841 }, { predicted: 0.131, observed: 0.142, n: 2841 }],
  importance: [{ feature: 'viewings_booked', label_ar: 'معاينات حجزها', mean_abs_shap: 0.359 }],
  report_md: '# تقرير موديل تقييم العملاء ls-1',
  versions: [
    { version: 'ls-1', trained_at: '2026-12-09T04:40:00Z', active: true, fit_to_use: true, on_disk: true, model: null, rule: null },
    { version: 'ls-2', trained_at: '2026-12-09T05:26:00Z', active: false, fit_to_use: true, on_disk: true, model: { pr_auc: 0.17, roc_auc: 0.85, recall_top10: 0.528, precision_top10: 0.13, brier: 0.02 }, rule: { pr_auc: 0.06, roc_auc: 0.6, recall_top10: 0.273, precision_top10: 0.07, brier: null } },
    { version: 'ls-0', trained_at: '2026-12-08T05:26:00Z', active: false, fit_to_use: false, on_disk: true, model: null, rule: null },
  ],
  last_run: '2026-12-09T05:26:44Z',
  scored_now: { hot: 1, warm: 2, cold: 6 },
}

describe('الأقرب للشراء', () => {
  it('cards with the score and the reasons; tabs; the name opens the SHAP waterfall', async () => {
    const { user } = renderStaff('/leads', {
      as: { ...NOUR, must_change_password: false },
      handlers: [http.get(`${API}/staff/lead-score/leads`, () => HttpResponse.json(LEADS)), http.get(`${API}/staff/lead-score/customers/c1`, () => HttpResponse.json(STORY))],
    })
    const sara = await screen.findByRole('listitem', { name: 'سارة مصطفى' })
    expect(within(sara).getByText('15%')).toBeInTheDocument()
    expect(within(sara).getByText('ساخن')).toBeInTheDocument()
    expect(within(sara).getByText('حجز 5 معاينات')).toBeInTheDocument() // the reasons, in plain sight
    expect(within(sara).getByText('آخر نشاط ليه من 14 يوم')).toBeInTheDocument()
    expect(within(sara).getByRole('link', { name: 'صفحة العميل' })).toHaveAttribute('href', '/customers/c1')
    expect(screen.getByRole('link', { name: 'الأقرب للشراء' })).toBeInTheDocument() // in the team's menu
    expect(screen.queryByRole('link', { name: 'موديل التقييم' })).toBeNull() // admins only

    await user.click(screen.getByRole('button', { name: /^دافي/ }))
    expect(screen.queryByRole('listitem', { name: 'سارة مصطفى' })).toBeNull()
    expect(screen.getByRole('listitem', { name: 'كريم عادل' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^الكل/ }))

    await user.click(within(screen.getByRole('listitem', { name: 'سارة مصطفى' })).getByRole('button', { name: /سارة مصطفى/ }))
    const dialog = await screen.findByRole('dialog', { name: 'ليه نسبة سارة مصطفى؟' })
    const fall = await within(dialog).findByRole('figure', { name: 'ليه نسبة سارة مصطفى 15%' })
    const rows = within(fall).getAllByRole('listitem')
    expect(rows[0]).toHaveTextContent('العميل المتوسط')
    expect(rows[1]).toHaveTextContent('معاينات حجزها: 5+1.40')
    expect(rows[3]).toHaveTextContent('أيام من آخر نشاط: 14.3−0.30')
    expect(rows[4]).toHaveTextContent('استثمار ولا سكن: مش معروف')
    expect(rows.at(-2)).toHaveTextContent('باقي المميزات (30)')
    expect(rows.at(-1)).toHaveTextContent('سارة مصطفى15%')
  })

  it('the model page: against the rule, activate a version, score now; staff are kept out', async () => {
    const posts: string[] = []
    const { user } = renderStaff('/lead-model', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/lead-score`, () => HttpResponse.json(PAGE)),
        http.post(`${API}/staff/lead-score/versions/:v/activate`, ({ params }) => (posts.push(`activate ${String(params.v)}`), HttpResponse.json({ ...PAGE.versions[1], active: true }))),
        http.post(`${API}/staff/lead-score/run`, () => (posts.push('run'), HttpResponse.json({ version: 'ls-1', scored: 9, written: 9, bands: { hot: 1, warm: 2, cold: 6 }, at: '2026-12-09T06:00:00Z' }))),
      ],
    })
    expect(await screen.findByText('ls-1', { selector: 'p' })).toBeInTheDocument()
    const against = screen.getByRole('region', { name: 'قصاد القاعدة الحالية' })
    expect(within(against).getByText('56%')).toBeInTheDocument()
    expect(within(against).getByText('33%')).toBeInTheDocument()
    const versions = screen.getByRole('region', { name: 'الإصدارات' })
    expect(within(versions).getByText('المفعّل')).toBeInTheDocument()
    expect(within(versions).getByText('ماغلبش القاعدة')).toBeInTheDocument()
    await user.click(within(versions).getByRole('button', { name: 'فعّل' }))
    expect(await screen.findByText(/اتفعّل ls-2/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'قيّم دلوقتي' }))
    expect(await screen.findByText('اتقيّم 9 عميل: ساخن 1، دافي 2، بارد 6.')).toBeInTheDocument()
    expect(posts).toEqual(['activate ls-2', 'run'])
  })

  it('keeps staff out of the model page', async () => {
    const { router } = renderStaff('/lead-model', { as: { ...NOUR, must_change_password: false } })
    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })
})
