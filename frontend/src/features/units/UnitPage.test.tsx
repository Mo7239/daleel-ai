import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { card, profile } from '@/test/units'

const answer = (body: unknown, status = 200) => [http.get(`${API}/units/:code`, () => HttpResponse.json(body as object, { status }))]

describe('<UnitPage />', () => {
  it('a guest is sent to sign in, and comes back to this unit after', async () => {
    const { router } = renderApp('/units/A-019')
    await vi.waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    expect(router.state.location.state).toEqual({ from: '/units/A-019' })
  })

  it('shows the unit: title, facts, details, building progress, video and the price box', async () => {
    renderApp('/units/A-019', { as: SARA })
    expect(await screen.findByRole('heading', { level: 1, name: 'شقة 3 غرف بجنينة' })).toBeInTheDocument()
    expect(screen.getByText(/المرحلة الأولى · عمارة A · الدور الأرضي · كود/)).toBeInTheDocument()
    expect(screen.getByText('173 م²')).toBeInTheDocument()
    expect(screen.getByText('61 م²')).toBeInTheDocument() // the garden
    expect(screen.getByText('دليل، التجمع الخامس، القاهرة الجديدة')).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'نسبة الإنجاز' })).toHaveAttribute('aria-valuenow', '100')
    expect(screen.getByLabelText('فيديو شقة 3 غرف بجنينة')).toHaveAttribute('src', '/media/videos/0123456789abcdef.mp4')

    const box = screen.getByRole('region', { name: 'السعر' })
    expect(box).toHaveTextContent('9,125,000')
    expect(within(box).getByRole('button', { name: 'احجز معاينة' })).toBeEnabled()
    expect(within(box).getByRole('link', { name: 'اسأل دليل عن الوحدة دي' })).toHaveAttribute('href', '/chat?unit=A-019')
    expect(box).toHaveTextContent('خصم 5% على الكاش')
    expect(box).toHaveTextContent('8,668,750')
    expect(box).toHaveTextContent('مقدم 2,737,500 · 12 قسط كل 3 شهور')
    expect(box).toHaveTextContent('532,292')
  })

  it('shows where the unit is, with a link to Google Maps', async () => {
    renderApp('/units/A-019', {
      as: SARA,
      handlers: answer(profile({ place: { lat: 30.0074, lng: 31.4913, maps_url: 'https://www.google.com/maps/search/?api=1&query=30.007400,31.491300', own: false } })),
    })
    const place = await screen.findByRole('region', { name: 'الموقع' })
    expect(place).toHaveTextContent('مكان دليل · التجمع الخامس، القاهرة الجديدة')
    expect(within(place).getByRole('link', { name: 'افتح في جوجل ماب' })).toHaveAttribute('href', 'https://www.google.com/maps/search/?api=1&query=30.007400,31.491300')
  })

  it('the gallery: arrows, the small photos, the full screen and Escape', async () => {
    const { user } = renderApp('/units/A-019', { as: SARA })
    const big = await screen.findByAltText('شقة 3 غرف بجنينة، صورة 1 من 6')
    expect(big).toHaveAttribute('src', '/media/photos/aaaaaaaaaaaaaaaa/large.webp')
    await user.click(screen.getAllByRole('button', { name: 'الصورة اللي بعدها' })[0]!)
    expect(screen.getByAltText('شقة 3 غرف بجنينة، صورة 2 من 6')).toHaveAttribute('src', '/media/photos/bbbbbbbbbbbbbbbb/large.webp')
    await user.click(screen.getByRole('button', { name: 'صورة 3' }))
    expect(screen.getByAltText('شقة 3 غرف بجنينة، صورة 3 من 6')).toBeInTheDocument()

    screen.getByRole('group', { name: 'صور الوحدة' }).focus()
    await user.keyboard('{ArrowLeft}') // reading right to left: left = next
    expect(screen.getByAltText('شقة 3 غرف بجنينة، صورة 4 من 6')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'كل الصور (6)' })) // the 4th small one: "+3 صور"
    const full = screen.getByRole('dialog', { name: 'كل الصور' })
    expect(within(full).getByText('4 / 6')).toBeInTheDocument()
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('a price being updated says so, and keeps the actions', async () => {
    renderApp('/units/E-306', {
      as: SARA,
      handlers: answer(profile({ card: card({ code: 'E-306', price_egp: null }), price_note_ar: 'السعر بيتحدّث حاليًا', plans: [] })),
    })
    const box = await screen.findByRole('region', { name: 'السعر' })
    expect(box).toHaveTextContent('السعر بيتحدّث حاليًا')
    expect(box).not.toHaveTextContent('خطط السداد')
    expect(within(box).getByRole('button', { name: 'احجز معاينة' })).toBeEnabled() // a viewing can still be booked
  })

  it('a sold unit: no price, no booking, and a way to similar units', async () => {
    renderApp('/units/A-019', {
      as: SARA,
      handlers: answer(profile({ card: card({ status: 'sold', price_egp: null }), plans: [] })),
    })
    const box = await screen.findByRole('region', { name: 'حالة الوحدة' })
    expect(box).toHaveTextContent('الوحدة دي اتباعت ومبقتش متاحة.')
    expect(within(box).getByRole('link', { name: 'شوف وحدات شبيهة' })).toHaveAttribute('href', '/units?type=apartment_3br&phase=P1')
    expect(screen.queryByRole('button', { name: /احجز معاينة/ })).toBeNull()
    expect(screen.queryByText('9,125,000')).toBeNull()
  })

  it('a reserved unit says a deposit is paid (not a viewing)', async () => {
    renderApp('/units/A-019', { as: SARA, handlers: answer(profile({ card: card({ status: 'reserved', price_egp: null }), plans: [] })) })
    expect(await screen.findByRole('region', { name: 'حالة الوحدة' })).toHaveTextContent('فيه عميل دفع جدية حجز للوحدة دي')
  })

  it('an unknown code: "الوحدة دي مش موجودة" and the way back', async () => {
    renderApp('/units/Z-999', { as: SARA, handlers: answer({ error: { code: 'not_found', message_ar: 'الوحدة دي مش موجودة.' } }, 404) })
    expect(await screen.findByRole('heading', { name: 'الوحدة دي مش موجودة' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'ارجع للوحدات' })).toHaveAttribute('href', '/units')
  })

  it('the API failing: the message and a retry that works', async () => {
    let calls = 0
    const { user } = renderApp('/units/A-019', {
      as: SARA,
      handlers: [http.get(`${API}/units/:code`, () => (++calls === 1 ? apiError(503, 'dependency_unavailable', 'في ضغط على السيستم دلوقتي.') : HttpResponse.json(profile())))],
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('في ضغط على السيستم دلوقتي.')
    await user.click(screen.getByRole('button', { name: 'حاول تاني' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'شقة 3 غرف بجنينة' })).toBeInTheDocument()
  })

  it('"مشاركة" copies the link', async () => {
    const { user } = renderApp('/units/A-019', { as: SARA })
    const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue()
    await user.click(await screen.findByRole('button', { name: 'مشاركة' }))
    expect(writeText).toHaveBeenCalledWith(expect.stringContaining('/units/A-019'))
    expect(await screen.findByText('اتنسخ الرابط')).toBeInTheDocument()
  })
})
