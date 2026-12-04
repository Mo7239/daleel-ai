// "الدعم الفني" (the team): the inbox and its tabs, the menu badge, one chat (full names, who is typing, "اتقرت"),
// two replying at once (someone_replied → "ابعت ردي برضه" / "امسح ردي"), and closing.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { Inbox, InboxRow, SupportThread } from '@/lib/api'
import { apiError } from '@/test/renderApp'
import { NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const ID = '6f1c2a7e-0b4d-4c55-9a8e-2d7b1e9c4f10'

const row = (over: Partial<InboxRow> = {}): InboxRow => ({
  id: ID,
  customer_id: 'c1',
  customer_name: 'سلمى أحمد',
  preview: 'الكود مش بيوصلني',
  state: 'new',
  last_staff: null,
  at: '2026-12-01T08:06:00Z',
  waiting_ar: '6 دقايق',
  ...over,
})
const inbox = (rows: InboxRow[] = [row(), row({ id: 'x2', customer_name: 'عمر خالد', state: 'waiting', last_staff: 'هبة', waiting_ar: '14 دقيقة' })]): Inbox => ({
  tab: 'waiting',
  rows,
  counts: { waiting: rows.length, answered: 1, closed: 4 },
})

const thread = (over: Partial<SupportThread> = {}): SupportThread => ({
  id: ID,
  customer: { id: 'c1', full_name: 'سلمى أحمد', phone: '01012345678', email: null, since: '2026-11-10T10:00:00Z' },
  state: 'waiting',
  messages: [
    { id: 1, author: 'customer', text: 'الكود مش بيوصلني', at: '2026-12-01T08:06:00Z', staff_name: null, mine: false },
    { id: 2, author: 'staff', text: 'جربي تاني بعد دقيقة.', at: '2026-12-01T08:07:00Z', staff_name: 'هبة علي', mine: false },
    { id: 3, author: 'customer', text: 'برضه مش جاي', at: '2026-12-01T08:09:00Z', staff_name: null, mine: false },
  ],
  last_id: 3,
  typing: ['هبة'],
  customer_seen_id: 2,
  open_now: true,
  ...over,
})

const threadAnswer = (first: SupportThread, later: Partial<SupportThread> = {}) =>
  http.get(`${API}/staff/support/:id`, ({ request }) =>
    HttpResponse.json(new URL(request.url).searchParams.has('after') ? { ...first, messages: [], ...later } : first),
  )

describe('الدعم الفني (الفريق)', () => {
  it('the inbox: new first, who replied before, and the menu badge', async () => {
    renderStaff('/support', {
      as: SALES,
      handlers: [http.get(`${API}/staff/support`, () => HttpResponse.json(inbox())), http.get(`${API}/staff/support/count`, () => HttpResponse.json({ waiting: 2 }))],
    })
    const rows = within(await screen.findByRole('list', { name: 'المحادثات' })).getAllByRole('listitem')
    expect(rows[0]).toHaveTextContent('سلمى أحمد')
    expect(rows[0]).toHaveTextContent('من 6 دقايق')
    expect(rows[0]).toHaveTextContent('جديدة · محدش رد لسه')
    expect(rows[1]).toHaveTextContent('مستنية رد · آخر رد من هبة')
    expect(await screen.findByLabelText('2 مستنية رد')).toBeInTheDocument()
  })

  it('one chat: full names, read marks, someone else typing', async () => {
    renderStaff(`/support/${ID}`, { as: SALES, handlers: [http.get(`${API}/staff/support`, () => HttpResponse.json(inbox())), threadAnswer(thread())] })
    const chat = await screen.findByRole('region', { name: 'محادثة سلمى أحمد' })
    expect(within(chat).getByText('01012345678')).toBeInTheDocument()
    const items = within(chat).getAllByRole('listitem').map((i) => i.textContent)
    expect(items.find((t) => t?.includes('جربي تاني'))).toContain('هبة علي')
    expect(items.find((t) => t?.includes('جربي تاني'))).toContain('10:07 الصبح · اتقرت')
    expect(within(chat).getByText('هبة بيكتب دلوقتي…')).toBeInTheDocument()
    expect(within(chat).getByRole('link', { name: 'صفحة العميل' })).toHaveAttribute('href', '/customers/c1')
  })

  it('someone replied first: their reply shows, my text stays, then I send mine anyway', async () => {
    const sent: unknown[] = []
    let first = true
    const { user } = renderStaff(`/support/${ID}`, {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/support`, () => HttpResponse.json(inbox())),
        threadAnswer(thread({ typing: [] }), {
          messages: [{ id: 4, author: 'staff', text: 'هبعتلك كود جديد دلوقتي.', at: '2026-12-01T08:10:00Z', staff_name: 'هبة علي', mine: false }],
          last_id: 4,
          state: 'answered',
        }),
        http.post(`${API}/staff/support/:id/typing`, () => new HttpResponse(null, { status: 204 })),
        http.post(`${API}/staff/support/:id/messages`, async ({ request }) => {
          sent.push(await request.json())
          if (first) {
            first = false
            return apiError(409, 'someone_replied', 'هبة لسه باعت رد للعميل وانت بتكتب. شوف رده الأول.')
          }
          return HttpResponse.json({ id: 5, author: 'staff', text: 'جربي الكود اللي هيوصلك.', at: '2026-12-01T08:11:00Z', staff_name: 'نور حسن', mine: true }, { status: 201 })
        }),
      ],
    })
    const box = await screen.findByRole('textbox', { name: 'ردك على العميل' })
    await user.type(box, 'جربي الكود اللي هيوصلك.{Enter}')
    expect(await screen.findByRole('alert')).toHaveTextContent('هبة لسه باعت رد للعميل وانت بتكتب')
    expect(await screen.findByText('هبعتلك كود جديد دلوقتي.')).toBeInTheDocument()
    expect(box).toHaveValue('جربي الكود اللي هيوصلك.')
    await user.click(screen.getByRole('button', { name: 'ابعت ردي برضه' }))
    expect(await screen.findByText('جربي الكود اللي هيوصلك.', { selector: 'p' })).toBeInTheDocument()
    expect(sent).toEqual([
      { body: 'جربي الكود اللي هيوصلك.', seen_id: 3, force: false },
      { body: 'جربي الكود اللي هيوصلك.', seen_id: 4, force: true },
    ])
    expect(screen.queryByRole('button', { name: 'ابعت ردي برضه' })).not.toBeInTheDocument()
  })

  it('"امسح ردي" drops my text; closing moves it to اتقفلت', async () => {
    const { user } = renderStaff(`/support/${ID}`, {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/support`, () => HttpResponse.json(inbox())),
        threadAnswer(thread({ typing: [] })),
        http.post(`${API}/staff/support/:id/typing`, () => new HttpResponse(null, { status: 204 })),
        http.post(`${API}/staff/support/:id/messages`, () => apiError(409, 'someone_replied', 'هبة لسه باعت رد للعميل وانت بتكتب. شوف رده الأول.')),
        http.post(`${API}/staff/support/:id/close`, () => HttpResponse.json(thread({ state: 'closed', typing: [], messages: [] }))),
      ],
    })
    const box = await screen.findByRole('textbox', { name: 'ردك على العميل' })
    await user.type(box, 'تمام{Enter}')
    await user.click(await screen.findByRole('button', { name: 'امسح ردي' }))
    expect(box).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'اتحلّت، اقفلها' }))
    expect(await screen.findByText('اتقفلت', { selector: 'span' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'اتحلّت، اقفلها' })).not.toBeInTheDocument()
  })
})
