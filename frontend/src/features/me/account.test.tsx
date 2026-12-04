import { screen, within } from '@testing-library/react'
import { http, HttpResponse, type RequestHandler } from 'msw'
import { describe, expect, it } from 'vitest'

import type { Customer } from '@/lib/api'
import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'

import { deviceName } from './devices'

const ME: Customer = { ...SARA, phone: '+201012345678', phone_verified: false }
const DEVICES = [
  { id: 'd1', created_at: '2026-11-20T10:00:00Z', last_used_at: '2026-11-24T20:15:00Z', user_agent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36', ip: null, current: true },
  { id: 'd2', created_at: '2026-11-21T10:00:00Z', last_used_at: '2026-11-23T09:00:00Z', user_agent: 'Mozilla/5.0 (Linux; Android 14) Chrome/131.0 Mobile Safari/537.36', ip: null, current: false },
]

function page(handlers: RequestHandler[] = []) {
  return renderApp('/me/account', {
    as: ME,
    handlers: [
      http.get(`${API}/me/account`, () => HttpResponse.json({ customer: ME, deletion: null })),
      http.get(`${API}/me/sessions`, () => HttpResponse.json(DEVICES)),
      ...handlers,
    ],
  })
}

describe('بياناتي', () => {
  it('the name and number: shown as people write them, saved, and the header follows', async () => {
    let sent: unknown
    const { user } = page([
      http.patch(`${API}/me/profile`, async ({ request }) => {
        sent = await request.json()
        return HttpResponse.json({ ...ME, full_name: 'سارة أحمد', first_name: 'سارة', phone: '+201098758454' })
      }),
    ])
    const card = await screen.findByRole('region', { name: 'الاسم والموبايل' })
    const phone = within(card).getByLabelText(/الموبايل/)
    expect(phone).toHaveValue('01012345678')
    expect(card).toHaveTextContent('مش متأكد لسه')
    await user.clear(within(card).getByLabelText('اسمك'))
    await user.type(within(card).getByLabelText('اسمك'), 'سارة أحمد')
    await user.clear(phone)
    await user.type(phone, '010 9875 8454')
    await user.click(within(card).getByRole('button', { name: 'احفظ' }))
    expect(await within(card).findByText('اتحفظ.')).toBeInTheDocument()
    expect(sent).toEqual({ full_name: 'سارة أحمد', phone: '+201098758454' })
  })

  it('the password: a wrong current one is shown under it; then the other devices are signed out', async () => {
    let tries = 0
    const { user } = page([
      http.post(`${API}/me/password`, () => {
        tries += 1
        return tries === 1 ? apiError(422, 'wrong_password', 'الباسورد الحالي مش صح.') : HttpResponse.json({ ended: 1 })
      }),
    ])
    const card = await screen.findByRole('region', { name: 'الباسورد' })
    await user.type(within(card).getByLabelText('الباسورد الحالي'), 'Wrong2026')
    await user.type(within(card).getByLabelText('الباسورد الجديد'), 'Better2027')
    await user.type(within(card).getByLabelText('اكتبه تاني'), 'Better2027')
    await user.click(within(card).getByRole('button', { name: 'غيّر الباسورد' }))
    expect(await within(card).findByText('الباسورد الحالي مش صح.')).toBeInTheDocument()
    await user.clear(within(card).getByLabelText('الباسورد الحالي'))
    await user.type(within(card).getByLabelText('الباسورد الحالي'), 'Daleel2026')
    await user.click(within(card).getByRole('button', { name: 'غيّر الباسورد' }))
    expect(await within(card).findByText('اتغير الباسورد، وخرّجنا جهاز تاني.')).toBeInTheDocument()
  })

  it('the email: a code to the new one, then it replaces the old one', async () => {
    const { user } = page([
      http.post(`${API}/me/contacts/verify-start`, () => HttpResponse.json({ to: 's***@work.com', expires_in_s: 600, resend_after_s: 60 }, { status: 202 })),
      http.post(`${API}/me/contacts/verify-confirm`, () => HttpResponse.json({ ...ME, email: 'sara@work.com' })),
    ])
    const card = await screen.findByRole('region', { name: 'الإيميل' })
    await user.click(within(card).getByRole('button', { name: 'غيّر الإيميل' }))
    await user.type(within(card).getByLabelText('الإيميل الجديد'), 'sara@work.com')
    await user.click(within(card).getByRole('button', { name: 'ابعت كود' }))
    expect(await within(card).findByText(/بعتنا كود لـ/)).toBeInTheDocument()
    await user.keyboard('123456')
    expect(await within(card).findByText('الإيميل الجديد اتأكد، ومن دلوقتي بتدخل بيه.')).toBeInTheDocument()
    expect(card).toHaveTextContent('sara@work.com')
  })

  it('marketing emails switch at once; WhatsApp waits ("قريبًا")', async () => {
    let sent: unknown
    const { user } = page([
      http.patch(`${API}/me/marketing`, async ({ request }) => {
        sent = await request.json()
        return HttpResponse.json({ marketing_email: true, marketing_whatsapp: false })
      }),
    ])
    const email = await screen.findByRole('switch', { name: 'على الإيميل' })
    expect(email).toHaveAttribute('aria-checked', 'false')
    await user.click(email)
    expect(email).toHaveAttribute('aria-checked', 'true')
    expect(sent).toEqual({ email: true })
    expect(screen.getByRole('switch', { name: 'على الواتساب (قريبًا)' })).toBeDisabled()
  })

  it('devices: each named, this one marked, the others signed out after asking', async () => {
    let ended = 0
    const { user } = page([http.post(`${API}/me/sessions/logout-others`, () => ((ended += 1), HttpResponse.json({ ended: 1 })))])
    const card = await screen.findByRole('region', { name: 'الأجهزة' })
    expect(await within(card).findByText('Chrome على Windows')).toBeInTheDocument()
    expect(within(card).getByText('Chrome على Android')).toBeInTheDocument()
    expect(within(card).getByText('الجهاز ده')).toBeInTheDocument()
    await user.click(within(card).getByRole('button', { name: 'اخرج من كل الأجهزة التانية' }))
    await user.click(screen.getByRole('button', { name: 'أيوه، خرّجهم' }))
    expect(await within(card).findByText('خرّجنا جهاز.')).toBeInTheDocument()
    expect(ended).toBe(1)
  })

  it('asking to delete the data: a request, shown with its code', async () => {
    const { user } = page([
      http.post(`${API}/me/deletion`, () => HttpResponse.json({ code: 'T-DEL123', due_ar: 'القسم المختص هيتواصل معاك قبل الخميس 26 نوفمبر الساعة 12 الضهر', days: 30, already_open: false })),
    ])
    const card = await screen.findByRole('region', { name: 'مسح بياناتي' })
    await user.click(within(card).getByRole('button', { name: 'اطلب مسح بياناتي' }))
    await user.click(screen.getByRole('button', { name: 'أيوه، ابعت الطلب' }))
    expect(await within(card).findByRole('status')).toHaveTextContent('طلبك مفتوح (T-DEL123)')
    expect(within(card).queryByRole('button', { name: 'اطلب مسح بياناتي' })).not.toBeInTheDocument()
  })
})

describe('deviceName', () => {
  it('names a device the way its owner recognises it', () => {
    expect(deviceName('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile Safari/604.1')).toBe('Safari على iPhone')
    expect(deviceName('Mozilla/5.0 (Windows NT 10.0) Chrome/131.0 Edg/131.0')).toBe('Edge على Windows')
    expect(deviceName(null)).toBe('جهاز مش معروف')
  })
})
