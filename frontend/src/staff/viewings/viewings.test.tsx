// "المعاينات": the day strip, a day's hours, حضر / محضرش, cancelling with a reason, closing an hour.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { BoardDay, BoardViewing } from '@/lib/api'
import { renderStaff, NOUR } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const STRIP = {
  today: '2026-11-26',
  days: [
    { day: '2026-11-25', label_ar: 'الأربع 25 نوفمبر', hint_ar: 'امبارح', closed: false, viewings: 0 },
    { day: '2026-11-26', label_ar: 'الخميس 26 نوفمبر', hint_ar: 'النهارده', closed: false, viewings: 2 },
    { day: '2026-11-27', label_ar: 'الجمعة 27 نوفمبر', hint_ar: 'بكرة', closed: true, viewings: 0 },
  ],
}
const viewing = (over: Partial<BoardViewing> = {}): BoardViewing => ({
  code: 'B-4K9Q2M',
  customer_name: 'كريم عادل',
  phone: '01055556666',
  unit_code: 'C-308',
  state: 'booked',
  cancel_reason_ar: null,
  can_mark: true,
  can_cancel: false,
  ...over,
})

function today(over: Partial<BoardDay> = {}): BoardDay {
  return {
    day: '2026-11-26',
    label_ar: 'الخميس 26 نوفمبر',
    closed: false,
    numbers: { total: 2, attended: 0, no_show: 0, pending: 2 },
    hours: [
      { id: 'h10', starts_at: '2026-11-26T10:00:00+02:00', label_ar: '10 الصبح', capacity: 3, booked: 1, closed: false, started: true, viewings: [viewing()] },
      {
        id: 'h12',
        starts_at: '2026-11-26T12:00:00+02:00',
        label_ar: '12 الضهر',
        capacity: 3,
        booked: 1,
        closed: false,
        started: false,
        viewings: [viewing({ code: 'B-7F3K9Q', customer_name: 'أحمد السيد', unit_code: 'B-203', can_mark: false, can_cancel: true })],
      },
      { id: 'h13', starts_at: '2026-11-26T13:00:00+02:00', label_ar: '1 الضهر', capacity: 3, booked: 0, closed: false, started: false, viewings: [] },
    ],
    ...over,
  }
}

describe('المعاينات', () => {
  it("opens on today: the strip, the numbers, each hour with who booked; حضر is recorded", async () => {
    let board = today()
    const marks: unknown[] = []
    const { user } = renderStaff('/viewings', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/viewings`, () => HttpResponse.json(STRIP)),
        http.get(`${API}/staff/viewings/days/:day`, () => HttpResponse.json(board)),
        http.post(`${API}/staff/viewings/:code/attendance`, async ({ request }) => {
          marks.push(await request.json())
          board = today({ numbers: { total: 2, attended: 1, no_show: 0, pending: 1 } })
          board.hours[0]!.viewings = [viewing({ state: 'attended' })]
          return HttpResponse.json(viewing({ state: 'attended' }))
        }),
      ],
    })
    expect(await screen.findByRole('button', { name: /النهارده/ })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /بكرة/ })).toHaveTextContent('أجازة')
    expect(screen.getByRole('button', { name: /النهارده/ })).toHaveTextContent('معاينتين')
    const ten = await screen.findByRole('listitem', { name: '10 الصبح' })
    expect(within(ten).getByText('01055556666')).toBeInTheDocument()
    await user.click(within(ten).getByRole('button', { name: 'حضر' }))
    expect(await within(ten).findByText('حضر', { selector: 'span' })).toBeInTheDocument()
    expect(marks).toEqual([{ attended: true }])
    expect(within(screen.getByRole('listitem', { name: '12 الضهر' })).queryByRole('button', { name: 'حضر' })).toBeNull()
  })

  it('cancelling asks why (the reason stays inside); an hour can be closed', async () => {
    const sent: unknown[] = []
    const { user } = renderStaff('/viewings?day=2026-11-26', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/viewings`, () => HttpResponse.json(STRIP)),
        http.get(`${API}/staff/viewings/days/:day`, () => HttpResponse.json(today())),
        http.post(`${API}/staff/viewings/:code/cancel`, async ({ request, params }) => {
          sent.push([params.code, await request.json()])
          return HttpResponse.json(viewing({ code: 'B-7F3K9Q', state: 'booked', cancel_reason_ar: 'العميل طلب يلغي' }))
        }),
        http.post(`${API}/staff/viewings/hours/:id/close`, ({ params }) => {
          sent.push(['close', params.id])
          return HttpResponse.json({ ...today().hours[2], closed: true })
        }),
      ],
    })
    const noon = await screen.findByRole('listitem', { name: '12 الضهر' })
    await user.click(within(noon).getByRole('button', { name: 'إلغاء' }))
    const dialog = screen.getByRole('dialog', { name: 'تلغي معاينة أحمد السيد؟' })
    await user.click(within(dialog).getByLabelText('العميل طلب يلغي'))
    await user.click(within(dialog).getByRole('button', { name: 'ألغي المعاينة' }))
    await user.click(within(screen.getByRole('listitem', { name: '1 الضهر' })).getByRole('button', { name: 'اقفل الميعاد' }))
    expect(sent).toEqual([['B-7F3K9Q', { reason: 'customer_asked' }], ['close', 'h13']])
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
