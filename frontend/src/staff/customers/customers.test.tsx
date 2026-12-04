// "العملاء": the list (search, chips, stage), one customer's page (stage with a reason, owner, notes, reminders,
// a full chat), booking a viewing for them, and an admin erasing a customer's data (the mobile typed to confirm).
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { Availability, CustomerDetail, CustomerRow, ErasePreview } from '@/lib/api'
import { ADMIN, renderStaff, NOUR } from '@/test/renderStaff'
import { API } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const ROW: CustomerRow = {
  id: 'c1',
  full_name: 'أحمد السيد',
  phone: '01011112222',
  stage: 'recommended',
  stage_ar: 'اترشحله وحدات',
  hot: true,
  hot_why: 'حدد الميزانية، سأل عن خطط السداد، حاجز معاينة',
  owner: 'نور حسن',
  last_ar: 'النهارده 11:20',
  viewings: 2,
  attended: 1,
  no_show: 1,
  open_requests: 1,
  next_reminder_ar: 'بكرة الساعة 4 العصر',
}

function customer(over: Partial<CustomerDetail> = {}): CustomerDetail {
  return {
    id: 'c1',
    full_name: 'أحمد السيد',
    phone: '01011112222',
    email: 'ahmed@example.com',
    joined_ar: '20 نوفمبر',
    marketing_ar: 'موافق على العروض',
    stage: 'recommended',
    stage_ar: 'اترشحله وحدات',
    hot: true,
    owner: { id: 's1', full_name: 'نور حسن' },
    wants: ['شقة 3 أوض', 'لحد 4 مليون'],
    liked: ['C-308'],
    rejected: [{ code: 'B-203', reason_ar: 'السعر' }],
    viewings: [{ code: 'B-1', unit_code: 'C-308', when_ar: 'السبت 21 نوفمبر', status_ar: 'محضرش' }],
    no_shows: 1,
    requests: [],
    chats: [{ id: 'ch1', started_ar: '20 نوفمبر', last_ar: '20 نوفمبر', messages: 6, preview: 'عاوز شقة في التجمع' }],
    notes: [],
    reminders: [],
    timeline: [{ at_ar: '20 نوفمبر', text: 'سجّل على الموقع', who: 'system' }],
    ...over,
  }
}

const CAL: Availability = {
  unit_code: 'C-308',
  minutes: 45,
  place_ar: 'مركز المبيعات',
  can_book: true,
  refusal_ar: null,
  my_viewing: null,
  days: [
    {
      day: '2026-11-28',
      label_ar: 'السبت 28 نوفمبر',
      state: 'open',
      free_count: 1,
      slots: [
        { starts_at: '2026-11-28T12:00:00+02:00', label_ar: '12 الضهر', state: 'free', reason_ar: null },
        { starts_at: '2026-11-28T13:00:00+02:00', label_ar: '1 الضهر', state: 'full', reason_ar: 'متملي' },
      ],
    },
  ],
}

describe('العملاء', () => {
  it('lists customers; the chips and the stage go to the API', async () => {
    const asked: string[] = []
    const { user } = renderStaff('/customers', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/customers`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json({ rows: [ROW], total: 1, page: 1, pages: 1 })
        }),
      ],
    })
    const link = await screen.findByRole('link', { name: 'أحمد السيد' })
    expect(link).toHaveAttribute('href', '/customers/c1')
    expect(screen.getByText('مهتم جدًا')).toBeInTheDocument()
    expect(screen.getByText('حدد الميزانية، سأل عن خطط السداد، حاجز معاينة')).toBeInTheDocument()
    expect(screen.getByText('بكرة الساعة 4 العصر')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'عملائي' }))
    await user.selectOptions(screen.getByLabelText('المرحلة'), 'won')
    await screen.findByText('1 عميل')
    expect(asked).toContain('?view=mine&page=1&stage=won')
  })

  it('a customer page: اشترى asks why; a note; خلصت on a reminder offers the next one', async () => {
    let c = customer({
      reminders: [
        {
          id: 'r1',
          due_at: '2026-11-27T16:00:00+02:00',
          due_ar: 'بكرة الساعة 4 العصر',
          note: 'يأكد الخصم',
          customer_id: 'c1',
          customer_name: 'أحمد السيد',
          status: 'open',
          postponed: 2,
          overdue: false,
          mine: true,
          owner: 'نور حسن',
        },
      ],
    })
    const sent: unknown[] = []
    const { user } = renderStaff('/customers/c1', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/customers/assignees`, () => HttpResponse.json({ staff: [{ id: 's1', full_name: 'نور حسن', role: 'staff' }] })),
        http.get(`${API}/staff/customers/c1`, () => HttpResponse.json(c)),
        http.get(`${API}/staff/customers/c1/chats/ch1`, () => HttpResponse.json({ id: 'ch1', lines: [{ role: 'customer', text: 'عاوز شقة في التجمع', at: '2026-11-20T10:00:00Z' }] })),
        http.post(`${API}/staff/customers/c1/stage`, async ({ request }) => {
          sent.push(await request.json())
          c = { ...c, stage: 'won', stage_ar: 'اشترى' }
          return HttpResponse.json(c)
        }),
        http.post(`${API}/staff/customers/c1/notes`, async ({ request }) => {
          sent.push(await request.json())
          c = { ...c, notes: [{ author: 'نور حسن', body: 'بيفضّل بعد 5', at_ar: 'دلوقتي' }] }
          return HttpResponse.json(c)
        }),
        http.post(`${API}/staff/reminders/r1/done`, () => {
          sent.push('done')
          const r = { ...c.reminders[0]!, status: 'done' as const }
          c = { ...c, reminders: [] }
          return HttpResponse.json(r)
        }),
      ],
    })
    expect(await screen.findByRole('heading', { name: 'أحمد السيد' })).toBeInTheDocument()
    expect(screen.getByText('اتأجلت مرتين')).toBeInTheDocument()
    expect(screen.getByText('سجّل على الموقع')).toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('المرحلة'), 'won')
    const why = screen.getByRole('dialog', { name: 'نقله لـ "اشترى"' })
    await user.type(within(why).getByLabelText('السبب'), 'حجز C-308 كاش')
    await user.click(within(why).getByRole('button', { name: 'احفظ' }))
    expect(await screen.findByDisplayValue('اشترى')).toBeInTheDocument()

    await user.type(screen.getByLabelText('ملاحظة'), 'بيفضّل بعد 5')
    await user.click(within(screen.getByRole('region', { name: 'ملاحظات الفريق' })).getByRole('button', { name: 'ضيف' }))
    expect(await screen.findByText('بيفضّل بعد 5')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'خلصت' }))
    expect(await screen.findByRole('dialog', { name: 'تحط المتابعة الجاية؟' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'رجوع' }))

    await user.click(screen.getByRole('button', { name: /عاوز شقة في التجمع/ }))
    expect(await within(screen.getByRole('dialog')).findByText('العميل')).toBeInTheDocument()
    expect(sent).toEqual([{ stage: 'won', reason: 'حجز C-308 كاش' }, { body: 'بيفضّل بعد 5' }, 'done'])
  })

  it('books a viewing for the customer with the site calendar', async () => {
    const booked: unknown[] = []
    const { user } = renderStaff('/customers/c1', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/customers/assignees`, () => HttpResponse.json({ staff: [] })),
        http.get(`${API}/staff/customers/c1`, () => HttpResponse.json(customer())),
        http.get(`${API}/staff/customers/c1/availability/C-308`, () => HttpResponse.json(CAL)),
        http.post(`${API}/staff/customers/c1/bookings`, async ({ request }) => {
          booked.push(await request.json())
          return HttpResponse.json({
            booked: true,
            result: 'booked',
            message_ar: 'اتحجزت',
            viewing: { code: 'B-9', unit_code: 'C-308', starts_at: CAL.days[0]!.slots[0]!.starts_at, when_ar: 'السبت 28 نوفمبر الساعة 12 الضهر', minutes: 45 },
            alternatives: [],
            replayed: false,
          })
        }),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'احجزله معاينة' }))
    const dialog = screen.getByRole('dialog', { name: 'احجز معاينة لـ أحمد السيد' })
    expect(await within(dialog).findByRole('button', { name: '1 الضهر' })).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: '12 الضهر' }))
    await user.click(within(dialog).getByRole('button', { name: 'احجز' }))
    expect(await screen.findByRole('status')).toHaveTextContent('اتحجزت معاينة C-308 السبت 28 نوفمبر الساعة 12 الضهر، واتبعتله إيميل التأكيد.')
    expect(booked).toEqual([{ unit_code: 'C-308', starts_at: '2026-11-28T12:00:00+02:00', idempotency_key: expect.any(String) }])
  })

  it("an admin erases a customer's data after typing their mobile", async () => {
    const preview: ErasePreview = {
      full_name: 'أحمد السيد',
      phone: '01011112222',
      email: 'ahmed@example.com',
      confirm_with: 'phone',
      request_code: 'T-3PX8QA',
      viewings: [{ unit_code: 'A-025', when_ar: 'الخميس 3 ديسمبر الساعة 11 الصبح' }],
      open_requests: 2,
      chats: 3,
      favorites: 4,
      email_goes: true,
    }
    let erased = ''
    const { user, router } = renderStaff('/customers/c1', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/customers/c1`, () => HttpResponse.json(customer())),
        http.get(`${API}/staff/customers/assignees`, () => HttpResponse.json({ staff: [] })),
        http.get(`${API}/staff/customers/c1/erase`, () => HttpResponse.json(preview)),
        http.post(`${API}/staff/customers/c1/erase`, async ({ request }) => ((erased = ((await request.json()) as { confirm: string }).confirm), new HttpResponse(null, { status: 204 }))),
        http.get(`${API}/staff/customers`, () => HttpResponse.json({ rows: [], total: 0, page: 1, pages: 1, counts: {} })),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'امسح بيانات العميل' }))
    const dialog = await screen.findByRole('dialog', { name: 'امسح بيانات أحمد السيد' })
    expect(await within(dialog).findByText(/عنده معاينة الخميس 3 ديسمبر/)).toBeInTheDocument()
    expect(within(dialog).getByText('عنده 2 طلبات مفتوحة هيتقفلوا.')).toBeInTheDocument()
    const go = within(dialog).getByRole('button', { name: 'امسح نهائي' })
    await user.type(within(dialog).getByLabelText(/اكتب رقم موبايل العميل/), '0101111')
    expect(go).toBeDisabled()
    await user.type(within(dialog).getByLabelText(/اكتب رقم موبايل العميل/), '2222')
    await user.click(go)
    await waitFor(() => expect(router.state.location.pathname).toBe('/customers'))
    expect(erased).toBe('01011112222')
  })

  it('sales staff never see the erase button', async () => {
    renderStaff('/customers/c1?erase=1', {
      as: SALES,
      handlers: [http.get(`${API}/staff/customers/c1`, () => HttpResponse.json(customer())), http.get(`${API}/staff/customers/assignees`, () => HttpResponse.json({ staff: [] }))],
    })
    expect(await screen.findByRole('heading', { name: 'أحمد السيد' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'امسح بيانات العميل' })).not.toBeInTheDocument()
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  })
})
