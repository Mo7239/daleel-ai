// "الطلبات": the tabs, claiming (someone else first), closing with an outcome and a reply, notes, the menu badge.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { QueueItem, RequestDetail } from '@/lib/api'
import { apiError } from '@/test/renderApp'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const counts = { waiting: 2, mine: 0, team: 1, stale: 1 }

const item = (over: Partial<QueueItem> = {}): QueueItem => ({
  code: 'T-7F3K9Q',
  reason: 'discount_request',
  reason_ar: 'طلب خصم',
  priority: 'normal',
  status: 'open',
  customer_name: 'أحمد السيد',
  created_at: '2026-11-26T07:12:00Z',
  created_ar: 'الخميس 26 نوفمبر الساعة 9 الصبح',
  overdue: false,
  stale: true,
  assigned_to: null,
  is_mine: false,
  outcome_ar: null,
  ...over,
})

const detail = (over: Partial<RequestDetail> = {}): RequestDetail => ({
  code: 'T-7F3K9Q',
  reason: 'discount_request',
  reason_ar: 'طلب خصم',
  customer_reason_ar: 'طلب خصم',
  priority: 'high',
  status: 'open',
  summary_ar: 'مهتم بـ B-203 وعاوز خصم على الكاش.',
  created_ar: 'الخميس 26 نوفمبر الساعة 9 الصبح',
  due_ar: 'المفروض حد يكلمه قبل الخميس 26 نوفمبر الساعة 11 الصبح',
  overdue: true,
  assigned_to: null,
  is_mine: false,
  outcome: null,
  outcome_ar: null,
  reply_ar: null,
  resolved_ar: null,
  resolved_by: null,
  can_claim: true,
  can_release: false,
  can_resolve: false,
  can_assign: false,
  customer: {
    id: 'c1',
    full_name: 'أحمد السيد',
    phone: '01012345678',
    email: 'ahmed@example.com',
    stage: 'qualified',
    stage_ar: 'عارف هو عاوز إيه',
    marketing_ar: 'مش موافق',
    joined_ar: 'الخميس 12 نوفمبر الساعة 1 الضهر',
  },
  wants: ['الميزانية: 5.5 مليون', 'النوع: شقة غرفتين'],
  liked: ['B-203'],
  rejected: [{ code: 'D-409', reason_ar: 'السعر' }],
  viewings: [],
  conversation: [
    { role: 'customer', text: 'ممكن خصم لو دفعت كاش؟', at: '2026-11-26T07:10:00Z', voice: true },
    { role: 'assistant', text: 'حوّلت طلبك لفريق المبيعات.', at: '2026-11-26T07:11:00Z' },
  ],
  notes: [],
  ...over,
})

const queue = (items: QueueItem[], tab = 'waiting') => http.get(`${API}/staff/requests`, () => HttpResponse.json({ tab, items, counts }))

describe('الطلبات', () => {
  it('the waiting tab: rows with their marks, the warning, the numbers', async () => {
    renderStaff('/requests', { as: SALES, handlers: [queue([item(), item({ code: 'T-2M8PXA', customer_name: 'سارة فؤاد', reason_ar: 'شكوى', priority: 'high', stale: false })])] })
    const list = await screen.findByRole('list', { name: 'الطلبات' })
    expect(within(list).getAllByRole('link')).toHaveLength(2)
    expect(within(list).getByText('محدش استلمه')).toBeInTheDocument()
    expect(within(list).getByText('أولوية عالية')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('طلب واحد عدّى عليه أكتر من ساعتين ومحدش استلمه.')
    expect(screen.getByRole('link', { name: /مستنية حد/ })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: /مع الفريق/ })).toHaveAttribute('href', '/requests?tab=team')
  })

  it("someone else claimed it first: their name, and the request reloaded", async () => {
    let claimed = false
    const { user } = renderStaff('/requests/T-7F3K9Q', {
      as: SALES,
      handlers: [
        queue([item()]),
        http.get(`${API}/staff/requests/T-7F3K9Q`, () =>
          HttpResponse.json(claimed ? detail({ status: 'assigned', can_claim: false, assigned_to: 'هبة علي' }) : detail()),
        ),
        http.post(`${API}/staff/requests/T-7F3K9Q/claim`, () => {
          claimed = true
          return apiError(409, 'already_claimed', 'الطلب ده استلمه هبة علي قبلك.')
        }),
      ],
    })
    const view = await screen.findByRole('region', { name: 'الطلب T-7F3K9Q' })
    expect(within(view).getByText('01012345678')).toBeInTheDocument()
    expect(within(view).getByRole('link', { name: 'اتصل بيه' })).toHaveAttribute('href', 'tel:01012345678')
    expect(within(view).getByText('ممكن خصم لو دفعت كاش؟')).toBeInTheDocument()
    expect(within(view).getByText('(صوت)')).toBeInTheDocument() // said in the voice screen
    expect(within(view).getByText('رفض: D-409 (السعر)')).toBeInTheDocument()
    await user.click(within(view).getByRole('button', { name: 'استلم الطلب' }))
    expect(await within(view).findByText('الطلب ده استلمه هبة علي قبلك.')).toBeInTheDocument()
    expect(await within(view).findByText(/مع هبة علي/)).toBeInTheDocument()
    expect(within(view).queryByRole('button', { name: 'استلم الطلب' })).toBeNull()
  })

  it('mine: a note, then closing it with an outcome and a reply (10 letters at least)', async () => {
    const sent: unknown[] = []
    let current = detail({ status: 'assigned', is_mine: true, assigned_to: 'نور حسن', can_claim: false, can_resolve: true, can_release: true })
    const { user } = renderStaff('/requests/T-7F3K9Q?tab=mine', {
      as: SALES,
      handlers: [
        queue([item({ status: 'assigned', is_mine: true })], 'mine'),
        http.get(`${API}/staff/requests/T-7F3K9Q`, () => HttpResponse.json(current)),
        http.post(`${API}/staff/requests/T-7F3K9Q/notes`, async ({ request }) => {
          sent.push(await request.json())
          current = { ...current, notes: [{ id: 1, author: 'نور حسن', body: 'هكلمه بعد الضهر', at_ar: 'دلوقتي', is_mine: true }] }
          return HttpResponse.json(current)
        }),
        http.post(`${API}/staff/requests/T-7F3K9Q/resolve`, async ({ request }) => {
          sent.push(await request.json())
          current = { ...current, status: 'resolved', can_resolve: false, can_release: false, outcome: 'follow_up', outcome_ar: 'محتاج متابعة', reply_ar: 'هنكلمك الأسبوع الجاي بخصوص الخصم.', resolved_by: 'نور حسن', resolved_ar: 'دلوقتي' }
          return HttpResponse.json(current)
        }),
      ],
    })
    const view = await screen.findByRole('region', { name: 'الطلب T-7F3K9Q' })
    await user.type(within(view).getByLabelText('ملاحظة جديدة'), 'هكلمه بعد الضهر')
    await user.click(within(view).getByRole('button', { name: 'أضف ملاحظة' }))
    expect(await within(view).findByText('هكلمه بعد الضهر')).toBeInTheDocument()

    await user.click(within(view).getByRole('button', { name: 'اقفل الطلب' }))
    const dialog = screen.getByRole('dialog', { name: 'اقفل الطلب T-7F3K9Q' })
    await user.click(within(dialog).getByLabelText('محتاج متابعة'))
    await user.type(within(dialog).getByLabelText('الرد للعميل'), 'قريب')
    expect(within(dialog).getByRole('button', { name: 'اقفل الطلب' })).toBeDisabled()
    await user.type(within(dialog).getByLabelText('الرد للعميل'), ' — هنكلمك الأسبوع الجاي بخصوص الخصم.')
    await user.clear(within(dialog).getByLabelText('الرد للعميل'))
    await user.type(within(dialog).getByLabelText('الرد للعميل'), 'هنكلمك الأسبوع الجاي بخصوص الخصم.')
    await user.click(within(dialog).getByRole('button', { name: 'اقفل الطلب' }))

    expect(await within(view).findByText('هنكلمك الأسبوع الجاي بخصوص الخصم.')).toBeInTheDocument()
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(sent).toEqual([{ body: 'هكلمه بعد الضهر' }, { outcome: 'follow_up', reply_ar: 'هنكلمك الأسبوع الجاي بخصوص الخصم.' }])
  })

  it('the menu shows how many wait; an admin can give a request to someone', async () => {
    const assigned: unknown[] = []
    const { user } = renderStaff('/requests/T-7F3K9Q', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/requests/counts`, () => HttpResponse.json(counts)),
        queue([item()]),
        http.get(`${API}/staff/requests/T-7F3K9Q`, () => HttpResponse.json(detail({ can_assign: true }))),
        http.get(`${API}/staff/requests/assignees`, () =>
          HttpResponse.json({ staff: [{ id: 's1', full_name: 'نور حسن', role: 'staff' }, { id: 's2', full_name: 'هبة علي', role: 'staff' }] }),
        ),
        http.post(`${API}/staff/requests/T-7F3K9Q/assign`, async ({ request }) => {
          assigned.push(await request.json())
          return HttpResponse.json(detail({ status: 'assigned', assigned_to: 'هبة علي', can_claim: false, can_assign: true, can_release: true }))
        }),
      ],
    })
    expect(await screen.findByLabelText('2 مستني')).toBeInTheDocument()
    const view = await screen.findByRole('region', { name: 'الطلب T-7F3K9Q' })
    await user.click(within(view).getByRole('button', { name: 'حوّله لموظف' }))
    const dialog = screen.getByRole('dialog', { name: 'حوّل الطلب لموظف' })
    await user.selectOptions(await within(dialog).findByLabelText('الموظف'), 's2')
    await user.click(within(dialog).getByRole('button', { name: 'حوّله' }))
    expect(await within(view).findByText(/مع هبة علي/)).toBeInTheDocument()
    expect(assigned).toEqual([{ staff_id: 's2' }])
  })

  it('a data-deletion request sends admins to the erase; sales staff only read that it is for admins', async () => {
    const del = detail({ reason: 'data_deletion', reason_ar: 'مسح البيانات' })
    const handlers = [http.get(`${API}/staff/requests/counts`, () => HttpResponse.json(counts)), queue([item()]), http.get(`${API}/staff/requests/T-7F3K9Q`, () => HttpResponse.json(del))]
    renderStaff('/requests/T-7F3K9Q', { as: ADMIN, handlers })
    const link = await screen.findByRole('link', { name: 'امسح بيانات العميل' })
    expect(link).toHaveAttribute('href', '/customers/c1?erase=1')
  })

  it('sales staff see that erasing is for admins', async () => {
    const del = detail({ reason: 'data_deletion', reason_ar: 'مسح البيانات' })
    renderStaff('/requests/T-7F3K9Q', { as: SALES, handlers: [http.get(`${API}/staff/requests/counts`, () => HttpResponse.json(counts)), queue([item()]), http.get(`${API}/staff/requests/T-7F3K9Q`, () => HttpResponse.json(del))] })
    expect(await screen.findByText('العميل طلب يمسح بياناته. المسح للأدمن بس.')).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'امسح بيانات العميل' })).not.toBeInTheDocument()
  })
})

