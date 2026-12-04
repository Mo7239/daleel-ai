import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { at, availability, viewing } from '@/test/bookings'
import { PAST, requestCard, viewingCard } from '@/test/me'
import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { B104, card, page } from '@/test/units'

const viewingsAnswer = (upcoming = [viewingCard()], past = [PAST]) =>
  http.get(`${API}/me/viewings`, () => HttpResponse.json({ upcoming, past, cutoff_ar: 'بساعتين' }))

describe('حجوزاتي', () => {
  it('a visitor signs in first, then comes back to it', async () => {
    const { router } = renderApp('/me/viewings')
    await vi.waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    expect(router.state.location.state).toEqual({ from: '/me/viewings' })
  })

  it('the coming viewing, the rule, and the past ones in their own tab', async () => {
    const { user } = renderApp('/me/viewings', { as: SARA, handlers: [viewingsAnswer()] })
    const item = await screen.findByRole('article')
    expect(item).toHaveTextContent('الخميس 3 ديسمبر الساعة 11 الصبح')
    expect(item).toHaveTextContent('B-4K9Q2M')
    expect(screen.getByText('تقدر تلغي في أي وقت قبل المعاينة، وتغيّر الميعاد قبلها بساعتين على الأقل.')).toBeInTheDocument()
    await user.click(screen.getByRole('tab', { name: /اللي فاتت/ }))
    expect(screen.getByRole('article')).toHaveTextContent('اتلغت')
    expect(screen.queryByRole('button', { name: 'إلغاء' })).not.toBeInTheDocument() // the past can't be changed
  })

  it('move a viewing: the calendar ignores its own hour, the new time is confirmed', async () => {
    const asked: string[] = []
    const sent: unknown[] = []
    const { user } = renderApp('/me/viewings', {
      as: SARA,
      handlers: [
        viewingsAnswer(),
        http.get(`${API}/units/:code/availability`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json(availability())
        }),
        http.post(`${API}/me/viewings/:code/reschedule`, async ({ request, params }) => {
          sent.push({ code: params.code, ...((await request.json()) as object) })
          return HttpResponse.json({ booked: true, result: 'booked', message_ar: 'تمام', viewing: viewing({ code: 'B-NEW777', starts_at: at(5, 13), when_ar: 'السبت 5 ديسمبر الساعة 1 الضهر' }), alternatives: [], replayed: false })
        }),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'غيّر الميعاد' }))
    const dialog = await screen.findByRole('dialog', { name: 'غيّر ميعاد المعاينة' })
    expect(dialog).toHaveTextContent('ميعادك دلوقتي: الخميس 3 ديسمبر الساعة 11 الصبح')
    await user.click(await within(dialog).findByRole('button', { name: /السبت 5 ديسمبر/ }))
    await user.click(within(dialog).getByRole('button', { name: '1 الضهر' }))
    await user.click(within(dialog).getByRole('button', { name: 'أكد الميعاد الجديد' }))
    expect(await within(dialog).findByRole('heading', { name: 'ميعادك اتغير' })).toBeInTheDocument()
    expect(asked[0]).toBe('?replacing=B-4K9Q2M')
    expect(sent).toMatchObject([{ code: 'B-4K9Q2M', starts_at: at(5, 13) }])
  })

  it('cancel asks first, with the exact viewing, then says it is done', async () => {
    let cancelled = 0
    const { user } = renderApp('/me/viewings', {
      as: SARA,
      handlers: [
        viewingsAnswer(),
        http.post(`${API}/me/viewings/:code/cancel`, () => {
          cancelled += 1
          return HttpResponse.json({ message_ar: 'تمام، لغينا معاينة الخميس 3 ديسمبر الساعة 11 الصبح.', viewing: viewing() })
        }),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'إلغاء' }))
    const ask = screen.getByRole('alertdialog', { name: 'تلغي المعاينة دي؟' })
    expect(ask).toHaveTextContent('الخميس 3 ديسمبر الساعة 11 الصبح')
    await user.click(within(ask).getByRole('button', { name: 'لأ، رجوع' }))
    expect(cancelled).toBe(0)
    await user.click(screen.getByRole('button', { name: 'إلغاء' }))
    await user.click(screen.getByRole('button', { name: 'أيوه، الغيها' }))
    expect(await screen.findByText('تمام، لغينا معاينة الخميس 3 ديسمبر الساعة 11 الصبح.')).toBeInTheDocument()
    expect(cancelled).toBe(1)
  })

  it('less than 2 hours before: moving is closed (and why), cancelling still works', async () => {
    renderApp('/me/viewings', {
      as: SARA,
      handlers: [viewingsAnswer([viewingCard({ can_change: false, change_note_ar: 'تغيير الميعاد لازم يكون قبل المعاينة بساعتين على الأقل. لو مش هتقدر تيجي، تقدر تلغيها.' })], [])],
    })
    expect(await screen.findByText(/تغيير الميعاد لازم يكون قبل المعاينة بساعتين/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'غيّر الميعاد' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'إلغاء' })).toBeEnabled()
  })
})

describe('المفضلة', () => {
  it('the heart on a card saves it; المفضلة lists it; "شيل من المفضلة" removes it', async () => {
    const calls: string[] = []
    let codes: string[] = []
    const { user, router } = renderApp('/units', {
      as: SARA,
      handlers: [
        http.get(`${API}/units`, () => HttpResponse.json(page([card(), B104]))),
        http.get(`${API}/me/favorites/codes`, () => HttpResponse.json({ codes })),
        http.put(`${API}/me/favorites/:code`, ({ params }) => {
          calls.push(`PUT ${String(params.code)}`)
          codes = [String(params.code), ...codes]
          return HttpResponse.json({ codes })
        }),
        http.delete(`${API}/me/favorites/:code`, ({ params }) => {
          calls.push(`DELETE ${String(params.code)}`)
          codes = codes.filter((c) => c !== params.code)
          return HttpResponse.json({ codes })
        }),
        http.get(`${API}/me/favorites`, () => HttpResponse.json({ cards: [card({ status: 'sold', price_egp: null })] })),
      ],
    })
    const heart = await screen.findByRole('button', { name: 'ضيف شقة 3 غرف بجنينة (A-019) للمفضلة' })
    await user.click(heart)
    expect(await screen.findByRole('button', { name: 'شيل شقة 3 غرف بجنينة (A-019) من المفضلة' })).toHaveAttribute('aria-pressed', 'true')
    expect(calls).toEqual(['PUT A-019'])

    await router.navigate('/me/favorites')
    const section = await screen.findByRole('region', { name: 'المفضلة' })
    expect((await within(section).findAllByText('اتباعت')).length).toBeGreaterThan(0) // a sold one stays, marked
    await user.click(within(section).getByRole('button', { name: /^شيل من المفضلة/ }))
    expect(await screen.findByText('لسه مفيش وحدات في المفضلة')).toBeInTheDocument()
    expect(calls).toEqual(['PUT A-019', 'DELETE A-019'])
  })

  it('a visitor tapping the heart is told why to sign in', async () => {
    const { user, router } = renderApp('/units', { handlers: [http.get(`${API}/units`, () => HttpResponse.json(page([card()])))] })
    await user.click(await screen.findByRole('button', { name: /للمفضلة/ }))
    await vi.waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    expect(await screen.findByRole('status')).toHaveTextContent('علشان تحفظ الوحدة في المفضلة')
  })
})

describe('طلباتي', () => {
  it('each request with its status; one nobody picked up can be withdrawn', async () => {
    let cancelled = 0
    const { user } = renderApp('/me/requests', {
      as: SARA,
      handlers: [
        http.get(`${API}/me/requests`, () =>
          HttpResponse.json({ requests: [requestCard(), requestCard({ code: 'T-ABC123', reason_ar: 'طلب خصم', status: 'assigned', status_ar: 'مع موظف المبيعات', can_cancel: false })] }),
        ),
        http.post(`${API}/me/requests/:code/cancel`, () => {
          cancelled += 1
          return cancelled === 1 ? HttpResponse.json({ message_ar: 'تمام، لغينا الطلب T-7F3K9Q، ومحدش هيكلمك بخصوصه.' }) : apiError(409, 'conflict', 'x')
        }),
      ],
    })
    const [open, assigned] = await screen.findAllByRole('article')
    expect(open).toHaveTextContent('هيتواصل معاك حد من فريق المبيعات قبل')
    expect(within(assigned!).queryByRole('button', { name: 'إلغاء الطلب' })).not.toBeInTheDocument()
    await user.click(within(open!).getByRole('button', { name: 'إلغاء الطلب' }))
    await user.click(screen.getByRole('button', { name: 'أيوه، الغيه' }))
    expect(await screen.findByText('تمام، لغينا الطلب T-7F3K9Q، ومحدش هيكلمك بخصوصه.')).toBeInTheDocument()
  })
})
