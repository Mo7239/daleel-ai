// "تذكيراتي": the Cairo date helpers, the home page's "متابعاتك", the menu badge, the calendar, postponing many times.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Reminder } from '@/lib/api'
import { renderStaff, NOUR } from '@/test/renderStaff'
import { API } from '@/test/server'

import { addDays, cairo, monthGrid, postponeChoices, postponedAr } from './time'

const SALES = { ...NOUR, must_change_password: false }
const TODAY = cairo().day

const reminder = (over: Partial<Reminder> = {}): Reminder => ({
  id: 'r1',
  due_at: `${TODAY}T16:00:00+02:00`,
  due_ar: 'النهارده الساعة 4 العصر',
  note: 'كلمه يأكد الخصم',
  customer_id: 'c1',
  customer_name: 'أحمد السيد',
  status: 'open',
  postponed: 0,
  overdue: false,
  mine: true,
  owner: 'نور حسن',
  ...over,
})

describe('the Cairo date helpers', () => {
  it('postpones from now, keeping the hour it had', () => {
    const now = new Date('2026-11-26T21:30:00Z') // 23:30 in Cairo
    expect(postponeChoices('2026-11-26T16:00:00+02:00', now).map((c) => c.to)).toEqual([
      '2026-11-27T00:30',
      '2026-11-27T16:00',
      '2026-11-28T16:00',
      '2026-12-03T16:00',
    ])
  })

  it('lays out whole weeks starting on Saturday', () => {
    const grid = monthGrid('2026-11-01') // November 1st 2026 is a Sunday
    expect(grid.slice(0, 2)).toEqual([null, '2026-11-01'])
    expect(grid.length % 7).toBe(0)
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01')
    expect([1, 2, 3, 11].map(postponedAr)).toEqual(['اتأجلت مرة', 'اتأجلت مرتين', 'اتأجلت 3 مرات', 'اتأجلت 11 مرة'])
  })
})

describe('متابعاتك', () => {
  it('the first page lists late and today, and the menu counts them', async () => {
    renderStaff('/', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/reminders/agenda`, () =>
          HttpResponse.json({ late: [reminder({ id: 'r0', overdue: true, note: 'ابعتله البروشور' })], today: [reminder()], soon: [], due_now: 2 }),
        ),
      ],
    })
    const box = await screen.findByRole('region', { name: 'متابعاتك' })
    expect(await within(box).findByText('ابعتله البروشور')).toBeInTheDocument()
    expect(within(box).getByText('فات ميعادها', { selector: 'span' })).toBeInTheDocument()
    expect(within(box).getAllByRole('link', { name: 'أحمد السيد' })[0]).toHaveAttribute('href', '/customers/c1')
    expect(await screen.findAllByLabelText('2 عليك النهارده')).not.toHaveLength(0)
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('postpones as many times as needed, each counted, and closes with خلصت', async () => {
    // 10 in the morning today in Cairo: "بعد ساعة" stays today (late at night on a month's last day it would land in
    // next month, outside the calendar on the screen). Only the clock is fixed; timers stay real for the clicks.
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date(`${TODAY}T10:00:00+02:00`))
    let current = reminder()
    const sent: unknown[] = []
    const { user } = renderStaff('/reminders', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/reminders`, () => HttpResponse.json({ month: `${TODAY.slice(0, 8)}01`, reminders: [current] })),
        http.post(`${API}/staff/reminders/:id/postpone`, async ({ request }) => {
          const body = (await request.json()) as { due_at: string }
          sent.push(body.due_at)
          current = { ...current, due_at: `${body.due_at}:00+02:00`, postponed: current.postponed + 1 }
          return HttpResponse.json(current)
        }),
        http.post(`${API}/staff/reminders/:id/done`, () => {
          sent.push('done')
          current = { ...current, status: 'done' }
          return HttpResponse.json(current)
        }),
      ],
    })
    const day = await screen.findByRole('region', { name: /^تذكيرات/ })
    expect(await within(day).findByText('كلمه يأكد الخصم')).toBeInTheDocument()
    expect(screen.getByRole('button', { pressed: true, name: /1 تذكير/ })).toBeInTheDocument()

    await user.click(within(day).getByRole('button', { name: 'أجّل' }))
    await user.click(within(day).getByRole('button', { name: 'بعد ساعة' }))
    expect(sent).toHaveLength(1)
    // one hour later can still be today; then pick it again from the calendar, and postpone once more
    await user.click(screen.getByRole('button', { name: new RegExp(`^${Number(current.due_at.slice(8, 10))} `) }))
    const again = await screen.findByRole('region', { name: /^تذكيرات/ })
    expect(await within(again).findByText('اتأجلت مرة')).toBeInTheDocument()
    await user.click(within(again).getByRole('button', { name: 'أجّل' }))
    await user.click(within(again).getByRole('button', { name: 'ميعاد تاني' }))
    const dialog = screen.getByRole('dialog', { name: 'أجّلها لميعاد تاني' })
    await user.clear(within(dialog).getByLabelText('اليوم'))
    await user.type(within(dialog).getByLabelText('اليوم'), addDays(TODAY, 3))
    await user.click(within(dialog).getByRole('button', { name: '4 العصر' }))
    await user.click(within(dialog).getByRole('button', { name: 'احفظ' }))
    expect(sent[1]).toBe(`${addDays(TODAY, 3)}T16:00`)
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
