// "أداء الفريق": the totals and one row per member for the chosen period, a member's details on click, the period
// sent to the API, and admins only.
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { MemberPerf, Performance } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const member = (over: Partial<MemberPerf> = {}): MemberPerf => ({
  id: 's1',
  full_name: 'نور حسن',
  role_ar: 'مبيعات',
  active: true,
  claimed: 24,
  closed: 22,
  pickup_ar: '9 دقايق',
  on_time_pct: 96,
  agreed: 11,
  outcomes: { 'اتفقنا / اتحل': 11, 'محتاج متابعة': 9, 'العميل مش مهتم': 2 },
  late: 1,
  longest_late: { code: 'T-7KD2QA', late_ar: 'ساعتين و10 دقايق' },
  attended: 8,
  no_show: 1,
  late_reminders: 0,
  prices_sent: 2,
  prices_live: 1,
  offers_sent: 1,
  offers_live: 1,
  ...over,
})
const perf = (period: Performance['period']): Performance => ({
  period,
  period_ar: period === '7d' ? 'آخر 7 أيام' : 'آخر 30 يوم',
  range_ar: 'من 31 أكتوبر لحد النهارده',
  totals: { closed: 37, pickup_ar: '15 دقيقة', on_time_pct: 91, attended: 13 },
  members: [member(), member({ id: 's2', full_name: 'أحمد سمير', on_time_pct: 82, late_reminders: 3, active: false })],
})

describe('أداء الفريق', () => {
  it('shows the totals and rows, a member on click, and asks again for another period', async () => {
    const asked: string[] = []
    const { user } = renderStaff('/performance', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/team/performance`, ({ request }) => {
          const p = new URL(request.url).searchParams.get('period') as Performance['period']
          asked.push(p)
          return HttpResponse.json(perf(p))
        }),
      ],
    })
    expect(await screen.findByText('15 دقيقة')).toBeInTheDocument()
    const ahmed = screen.getByText('أحمد سمير').closest('tr')!
    expect(within(ahmed).getByText('82%')).toHaveClass('text-warn')
    expect(within(ahmed).getByText(/موقوف/)).toBeInTheDocument()
    await user.click(screen.getByText('نور حسن'))
    const detail = screen.getByRole('region', { name: 'تفاصيل نور حسن' })
    expect(within(detail).getByText('اتفقنا / اتحل 11 · محتاج متابعة 9 · العميل مش مهتم 2')).toBeInTheDocument()
    expect(within(detail).getByRole('link', { name: '(T-7KD2QA)' })).toHaveAttribute('href', '/requests/T-7KD2QA')
    await user.click(screen.getByRole('button', { name: 'آخر 7 أيام' }))
    await waitFor(() => expect(asked).toEqual(['30d', '7d']))
    expect(await screen.findByRole('heading', { name: 'نور حسن · آخر 7 أيام' })).toBeInTheDocument()
  })

  it('is for admins only', async () => {
    const { router } = renderStaff('/performance', { as: { ...NOUR, must_change_password: false } })
    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
  })
})
