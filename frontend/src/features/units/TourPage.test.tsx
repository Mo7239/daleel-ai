// "جوه الوحدة" (batch T3): the tour page — its rooms, the walk-to points, the plan, the way back and "اسأل دليل"
// beside it, which sends the room the customer stands in with every question (batch T1b) —
// a unit without a tour, and the unit's page leading to it. The 360° itself needs a GPU (jsdom has none): the page
// says so and everything else still works (the doorway circles stay hidden until a 360° is drawn under them).
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { reply, sendAnswers } from '@/test/chat'
import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { TOUR } from '@/test/tours'
import { profile } from '@/test/units'

const tour = (body: unknown = TOUR, status = 200) => [http.get(`${API}/units/:code/tour`, () => HttpResponse.json(body as object, { status }))]

describe('جوه الوحدة', () => {
  it('opens in its first room: the doorways, the rooms, the plan and the way back', async () => {
    const { user } = renderApp('/units/A-019/tour', { handlers: tour() }) // anyone with the link
    expect(await screen.findByRole('heading', { level: 1 })).toHaveTextContent('A-019 · جوه الوحدة')
    expect(screen.getByText('شقة تجربة · 3 أوض 360')).toBeInTheDocument()
    expect(screen.getByLabelText(/الريسبشن، صورة 360 درجة/)).toBeInTheDocument()
    expect(screen.getByLabelText('امشي لـالمطبخ')).toBeInTheDocument()
    expect(screen.getByLabelText('امشي لـالطرقة')).toBeInTheDocument()

    const rooms = screen.getByRole('group', { name: 'الأوض' })
    expect(within(rooms).getAllByRole('button').map((b) => b.textContent)).toEqual(['الريسبشن', 'المطبخ', 'الطرقة']) // no 360°, no chip
    expect(within(rooms).getByRole('button', { name: 'الريسبشن' })).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-room="reception"]')).toHaveAttribute('data-here')
    expect(document.querySelector('[data-room="balcony"]')).toHaveAttribute('data-off')

    await user.click(screen.getByLabelText('امشي لـالمطبخ')) // shown once the 360° is drawn
    expect(within(rooms).getByRole('button', { name: 'المطبخ' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByText('حوالي 24.5 م²')).toBeInTheDocument()
    expect(screen.getByLabelText('امشي لـالريسبشن')).toBeInTheDocument()
    expect(document.querySelector('[data-room="kitchen"]')).toHaveAttribute('data-here')

    await user.click(document.querySelector('[data-room="reception"] .bg')!) // the plan is a map of buttons too
    expect(within(rooms).getByRole('button', { name: 'الريسبشن' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(document.querySelector('[data-room="balcony"] .bg')!) // outdoors: nothing to walk into
    expect(within(rooms).getByRole('button', { name: 'الريسبشن' })).toHaveAttribute('aria-pressed', 'true')

    expect(screen.getByRole('link', { name: 'رجوع للوحدة' })).toHaveAttribute('href', '/units/A-019')
    const ask = screen.getByRole('region', { name: 'اسأل دليل عن الوحدة دي' })   // a visitor: sign in first
    expect(within(ask).getByRole('link', { name: 'ادخل واسأل دليل' })).toHaveAttribute('href', '/login')
    expect(screen.getByText('التصميم والفرش للتوضيح · المساحات تقريبية')).toBeInTheDocument()
  })

  it('asking Daleel sends the room the customer stands in and where they look', async () => {
    const seen: unknown[] = []
    const { user } = renderApp('/units/A-019/tour', {
      as: SARA,
      handlers: [...tour(), sendAnswers([['status', { key: 'get_route_in_unit', text: 'بشوفلك الطريق جوه الشقة…' }], ['reply', reply({ text: 'من مكانك، الباب اللي قدامك هيوديك للمطبخ.' })]], seen)],
    })
    const ask = await screen.findByRole('region', { name: 'اسأل دليل عن الوحدة دي' })
    await vi.waitFor(() => expect(ask).toHaveTextContent('عارف إنك واقف في الريسبشن'))
    await user.click(within(ask).getByRole('button', { name: 'أروح للمطبخ منين؟' }))
    expect(await within(ask).findByText('من مكانك، الباب اللي قدامك هيوديك للمطبخ.', {}, { timeout: 3000 })).toBeInTheDocument()
    expect(seen[0]).toEqual({ conversation_id: null, text: 'أروح للمطبخ منين؟', tour: { unit_code: 'A-019', room: 'reception', facing: 0 } })

    await user.click(within(screen.getByRole('group', { name: 'الأوض' })).getByRole('button', { name: 'المطبخ' }))
    await vi.waitFor(() => expect(ask).toHaveTextContent('عارف إنك واقف في المطبخ'))
    await user.type(within(ask).getByRole('textbox'), 'الأوضة دي فيها شباك؟{Enter}')
    await vi.waitFor(() => expect(seen).toHaveLength(2))
    expect(seen[1]).toMatchObject({ text: 'الأوضة دي فيها شباك؟', tour: { unit_code: 'A-019', room: 'kitchen' } })
    expect(within(ask).getByRole('link', { name: 'كمّل في صفحة المحادثة' })).toHaveAttribute('href', expect.stringMatching(/^\/chat\//))
  })

  it('a unit without a tour says so and leads back to its page', async () => {
    renderApp('/units/A-019/tour', { handlers: [http.get(`${API}/units/:code/tour`, () => apiError(404, 'not_found', 'مفيش جولة.'))] })
    expect(await screen.findByText('الوحدة دي مالهاش جولة لسه')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'افتح صفحة الوحدة' })).toHaveAttribute('href', '/units/A-019')
  })

  it("the unit's page leads to its tour only when it has one", async () => {
    renderApp('/units/A-019', { as: SARA, handlers: [http.get(`${API}/units/:code`, () => HttpResponse.json(profile({ tour: { layout: 'A3', name_ar: 'شقة تجربة', rooms: 8 } })))] })
    const inside = await screen.findByRole('region', { name: 'جوه الوحدة' })
    expect(within(inside).getByRole('link')).toHaveAttribute('href', '/units/A-019/tour')
    expect(inside).toHaveTextContent('8 أوض بصور 360')
  })

  it('no tour: no section', async () => {
    renderApp('/units/A-019', { as: SARA })
    expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'جوه الوحدة' })).not.toBeInTheDocument()
  })
})
