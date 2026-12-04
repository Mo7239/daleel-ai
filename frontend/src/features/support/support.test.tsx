// الدعم الفني (the customer): signing in first, the chat (the team member's first name, "اتبعتت" / "اتقرت",
// "الفريق بيكتب…", outside working hours), sending, a refused message, and the dot on the header.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import type { SupportChat, SupportLine } from '@/lib/api'
import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'

const line = (over: Partial<SupportLine> = {}): SupportLine => ({ id: 1, mine: true, text: 'مش عارفة أغيّر رقم موبايلي', at: '2026-12-01T08:06:00Z', who: null, ...over })

const chat = (over: Partial<SupportChat> = {}): SupportChat => ({
  messages: [line(), line({ id: 2, mine: false, text: 'من بياناتي، دوسي على تعديل جنب الرقم.', at: '2026-12-01T08:08:00Z', who: 'نور' }), line({ id: 3, text: 'لسه مش ظاهر', at: '2026-12-01T08:10:00Z' })],
  team_seen_id: 2,
  team_typing: false,
  open_now: true,
  hours_ar: 'من السبت للخميس، من 9 الصبح لـ 6 المسا',
  closed: false,
  ...over,
})

const answer = (first: SupportChat) =>
  http.get(`${API}/support`, ({ request }) => (new URL(request.url).searchParams.has('after') ? HttpResponse.json({ ...first, messages: [] }) : HttpResponse.json(first)))

describe('الدعم الفني', () => {
  it('a visitor signs in first, then comes back to it', async () => {
    const { router } = renderApp('/support')
    await vi.waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    expect(router.state.location.state).toEqual({ from: '/support' })
  })

  it('the chat: the team by first name, read marks, the team typing', async () => {
    renderApp('/support', { as: SARA, handlers: [answer(chat({ team_typing: true }))] })
    await screen.findByText('لسه مش ظاهر')
    const items = within(screen.getByRole('list', { name: 'المحادثة' })).getAllByRole('listitem')
    const texts = items.map((i) => i.textContent)
    expect(texts.find((t) => t?.includes('دوسي على تعديل'))).toContain('فريق دليل · نور')
    expect(texts.find((t) => t?.includes('أغيّر رقم'))).toContain('10:06 الصبح · اتقرت')
    expect(texts.find((t) => t?.includes('لسه مش ظاهر'))).toContain('اتبعتت')
    expect(screen.getByText('الفريق بيكتب…')).toBeInTheDocument()
    expect(screen.getByText('الفريق متاح دلوقتي')).toBeInTheDocument()
  })

  it('sends a message, and says when the team answers outside working hours', async () => {
    const sent: unknown[] = []
    const { user } = renderApp('/support', {
      as: SARA,
      handlers: [
        answer(chat({ messages: [], team_seen_id: null, open_now: false })),
        http.post(`${API}/support/messages`, async ({ request }) => {
          sent.push(await request.json())
          return HttpResponse.json(line({ id: 9, text: 'الكود مش بيوصلني', at: new Date().toISOString() }), { status: 201 })
        }),
      ],
    })
    expect(await screen.findByText('اكتب مشكلتك وحد من الفريق هيرد عليك هنا')).toBeInTheDocument()
    await user.type(screen.getByRole('textbox', { name: 'رسالتك للفريق' }), 'الكود مش بيوصلني{Enter}')
    expect(await screen.findByText('الكود مش بيوصلني', { selector: 'p' })).toBeInTheDocument()
    expect(sent).toEqual([{ body: 'الكود مش بيوصلني' }])
    expect(screen.getByRole('textbox', { name: 'رسالتك للفريق' })).toHaveValue('')
    expect(screen.getByText(/الفريق مش متاح دلوقتي. رسالتك وصلت، وهنرد عليك من السبت للخميس/)).toBeInTheDocument()
  })

  it('a refused message keeps the text and says why', async () => {
    const { user } = renderApp('/support', {
      as: SARA,
      handlers: [answer(chat()), http.post(`${API}/support/messages`, () => apiError(429, 'rate_limited', 'طلبات كتير. جرّب تاني بعد 5 دقايق.'))],
    })
    const box = await screen.findByRole('textbox', { name: 'رسالتك للفريق' })
    await user.type(box, 'تاني{Enter}')
    expect(await screen.findByText('طلبات كتير. جرّب تاني بعد 5 دقايق.')).toBeInTheDocument()
    expect(box).toHaveValue('تاني')
  })

  it('the header shows a dot while a team reply is unread', async () => {
    renderApp('/units', { as: SARA, handlers: [http.get(`${API}/support/unread`, () => HttpResponse.json({ unread: 2 }))] })
    expect(await screen.findByRole('link', { name: 'الدعم الفني، فيه 2 ردود جديدة' })).toHaveAttribute('href', '/support')
  })
})
