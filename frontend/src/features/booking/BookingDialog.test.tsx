import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { at, availability, viewing } from '@/test/bookings'
import { profile } from '@/test/units'

import { icsTime, viewingIcs } from './ics'

type Sent = { unit_code: string; starts_at: string; idempotency_key: string }

function server(reply: (body: Sent, n: number) => Response, calendar = availability()) {
  const sent: Sent[] = []
  const handlers = [
    http.get(`${API}/units/:code/availability`, () => HttpResponse.json(calendar)),
    http.post(`${API}/bookings`, async ({ request }) => {
      const body = (await request.json()) as Sent
      sent.push(body)
      return reply(body, sent.length)
    }),
  ]
  return { sent, handlers }
}

const booked = (starts_at: string) =>
  HttpResponse.json({ booked: true, result: 'booked', message_ar: 'تمام', viewing: viewing({ starts_at, when_ar: 'السبت 5 ديسمبر الساعة 1 الضهر' }), alternatives: [], replayed: false }, { status: 201 })

async function openDialog(handlers: ReturnType<typeof server>['handlers']) {
  const app = renderApp('/units/A-019', { as: SARA, handlers })
  const box = await screen.findByRole('region', { name: 'السعر' }) // (the phone bar has the same button)
  await app.user.click(within(box).getByRole('button', { name: 'احجز معاينة' }))
  return { ...app, dialog: await screen.findByRole('dialog', { name: 'احجز معاينة' }) }
}

describe('<BookingDialog />', () => {
  it('the calendar: full, closed and past days cannot be chosen; the first bookable day is chosen for you', async () => {
    const { dialog } = await openDialog(server(() => booked('')).handlers)
    const grid = await within(dialog).findByRole('grid', { name: 'أيام المعاينة' })
    expect(within(grid).getByRole('button', { name: 'الأربعاء 2 ديسمبر، اليوم مليان' })).toBeDisabled()
    expect(within(grid).getByRole('button', { name: 'الجمعة 4 ديسمبر، مفيش معاينات' })).toBeDisabled()
    expect(within(grid).getByRole('button', { name: 'الثلاثاء 1 ديسمبر، المواعيد خلصت' })).toBeDisabled()
    expect(within(grid).getByRole('button', { name: 'الخميس 3 ديسمبر، فاضل 2 مواعيد' })).toHaveAttribute('aria-pressed', 'true')
    expect(within(grid).getByRole('columnheader', { name: 'سبت' })).toBeInTheDocument() // the week starts on Saturday

    const times = within(dialog).getByRole('group', { name: 'مواعيد الخميس 3 ديسمبر' })
    expect(within(times).getByRole('button', { name: '11 الصبح' })).toBeEnabled()
    expect(within(times).getByRole('button', { name: '2 الضهر: فيه عميل تاني بيعاين الوحدة دي في الميعاد ده' })).toBeDisabled()
    expect(within(dialog).getByRole('button', { name: 'أكد الحجز' })).toBeDisabled() // a day, but no time yet
  })

  it('choose a day and a time, confirm once: the booking, its code, and the unit page knows', async () => {
    const { sent, handlers } = server((body) => booked(body.starts_at))
    const { user, dialog } = await openDialog(handlers)
    await user.click(within(dialog).getByRole('button', { name: /السبت 5 ديسمبر/ }))
    await user.click(within(dialog).getByRole('button', { name: '1 الضهر' }))
    expect(dialog).toHaveTextContent('معاينة يوم السبت 5 ديسمبر الساعة 1 الضهر')
    await user.click(within(dialog).getByRole('button', { name: 'أكد الحجز' }))

    expect(await within(dialog).findByText('معاينتك اتأكدت')).toBeInTheDocument()
    expect(dialog).toHaveTextContent('B-4K9Q2M')
    expect(sent).toHaveLength(1)
    expect(sent[0]).toMatchObject({ unit_code: 'A-019', starts_at: at(5, 13) })
    expect(sent[0]?.idempotency_key).toMatch(/^[a-f0-9]{32}$/)

    await user.click(within(dialog).getByRole('button', { name: 'تمام' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByRole('region', { name: 'السعر' })).toHaveTextContent('عندك معاينة السبت 5 ديسمبر الساعة 1 الضهر')
    expect(screen.queryByRole('button', { name: 'احجز معاينة' })).toBeNull()
  })

  it('the time was taken meanwhile: why, and the nearest free times one tap away (the same key on retry)', async () => {
    const { sent, handlers } = server((body, n) =>
      n === 1
        ? HttpResponse.json({
            booked: false, result: 'unit_taken', viewing: null, replayed: false,
            message_ar: 'فيه عميل تاني لسه حاجز معاينة للوحدة دي في نفس الميعاد. اختار ميعاد من دول:',
            alternatives: [{ starts_at: at(5, 16), label_ar: 'السبت 5 ديسمبر الساعة 4 العصر' }],
          })
        : booked(body.starts_at),
    )
    const { user, dialog } = await openDialog(handlers)
    await user.click(within(dialog).getByRole('button', { name: /السبت 5 ديسمبر/ }))
    await user.click(within(dialog).getByRole('button', { name: '10 الصبح' }))
    await user.click(within(dialog).getByRole('button', { name: 'أكد الحجز' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('فيه عميل تاني لسه حاجز معاينة')
    await user.click(within(dialog).getByRole('button', { name: 'السبت 5 ديسمبر الساعة 4 العصر' }))
    expect(dialog).toHaveTextContent('معاينة يوم السبت 5 ديسمبر الساعة 4 العصر')
    await user.click(within(dialog).getByRole('button', { name: 'أكد الحجز' }))
    expect(await within(dialog).findByText('معاينتك اتأكدت')).toBeInTheDocument()
    expect(sent.map((s) => s.starts_at)).toEqual([at(5, 10), at(5, 16)])
    expect(sent[0]?.idempotency_key).toBe(sent[1]?.idempotency_key)
  })

  it('when booking is not possible it says why (already booked this unit)', async () => {
    const { dialog } = await openDialog(
      server(() => booked(''), availability({ can_book: false, refusal_ar: 'عندك معاينة للوحدة دي بالفعل.', my_viewing: viewing() })).handlers,
    )
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('عندك معاينة للوحدة دي بالفعل.')
    expect(dialog).toHaveTextContent('كود الحجز B-4K9Q2M')
  })

  it('Escape closes it', async () => {
    const { user } = await openDialog(server(() => booked('')).handlers)
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a unit already booked shows the viewing instead of the button', async () => {
    renderApp('/units/A-019', { as: SARA, handlers: [http.get(`${API}/units/:code`, () => HttpResponse.json(profile({ my_viewing: viewing() })))] })
    const box = await screen.findByRole('region', { name: 'السعر' })
    expect(box).toHaveTextContent('عندك معاينة الخميس 3 ديسمبر الساعة 11 الصبح')
    expect(within(box).getByRole('button', { name: 'ضيفه للتقويم' })).toBeInTheDocument()
    expect(within(box).queryByRole('button', { name: 'احجز معاينة' })).toBeNull()
  })
})

describe('ics', () => {
  it('a calendar file every calendar app opens (UTC times, the code, a reminder two hours before)', () => {
    expect(icsTime('2026-12-05T13:00:00+02:00')).toBe('20261205T110000Z')
    const file = viewingIcs(viewing({ starts_at: at(5, 13) }), 'شقة 3 غرف, بجنينة', 'مركز مبيعات دليل، التجمع الخامس', new Date('2026-11-22T10:00:00Z'))
    expect(file.split('\r\n')).toEqual(expect.arrayContaining([
      'UID:B-4K9Q2M@daleel', 'DTSTART:20261205T110000Z', 'DTEND:20261205T120000Z', 'TRIGGER:-PT2H',
      'SUMMARY:معاينة شقة 3 غرف\\, بجنينة (A-019)', 'DESCRIPTION:كود الحجز: B-4K9Q2M',
    ]))
    expect(file.endsWith('END:VCALENDAR\r\n')).toBe(true)
    vi.restoreAllMocks()
  })
})
