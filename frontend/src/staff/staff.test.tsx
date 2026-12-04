// The team dashboard: sign in by mobile number, the forced first password, and the admin's "الموظفين" page.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { Member, StaffMe } from '@/lib/api'
import { apiError } from '@/test/renderApp'
import { ADMIN, NOUR, renderStaff, STAFF_TOKEN as token } from '@/test/renderStaff'
import { API } from '@/test/server'

const member = (over: Partial<Member> = {}): Member => ({
  id: 'a1',
  full_name: 'محمد واصف',
  phone: '01000000001',
  role: 'admin',
  status: 'active',
  last_login_at: '2026-11-25T10:00:00Z',
  created_at: '2026-11-20T10:00:00Z',
  is_me: true,
  ...over,
})

describe('signing in to the team dashboard', () => {
  it('by mobile number; a temporary password must be replaced first (typed twice), then the dashboard opens', async () => {
    let me: StaffMe = NOUR
    const bodies: unknown[] = []
    const { router, user } = renderStaff('/', {
      handlers: [
        http.post(`${API}/staff/auth/login`, async ({ request }) => {
          bodies.push(await request.json())
          return HttpResponse.json({ ...token, role: 'staff', first_name: 'نور', must_change_password: true })
        }),
        http.get(`${API}/staff/me`, () => HttpResponse.json(me)),
        http.post(`${API}/staff/auth/password`, async ({ request }) => {
          bodies.push(await request.json())
          me = { ...NOUR, must_change_password: false }
          return new HttpResponse(null, { status: 204 })
        }),
      ],
    })
    expect(await screen.findByRole('heading', { name: 'ادخل لحسابك' })).toBeInTheDocument()
    await user.type(screen.getByLabelText('رقم الموبايل'), '01012345678')
    await user.type(screen.getByLabelText('الباسورد'), 'Kx7mPq9rTz2w')
    await user.click(screen.getByRole('button', { name: 'دخول' }))

    expect(await screen.findByRole('heading', { name: 'أهلًا نور، اختار باسوردك' })).toBeInTheDocument()
    expect(screen.queryByLabelText('الباسورد المؤقت')).toBeNull() // just typed it: not asked again
    await user.type(screen.getByLabelText('الباسورد الجديد'), 'Nour2026x')
    await user.type(screen.getByLabelText('اكتبه تاني'), 'Nour2026y')
    await user.click(screen.getByRole('button', { name: 'احفظ وادخل' }))
    expect(await screen.findByText('الباسوردين مش زي بعض، اكتبه تاني.')).toBeInTheDocument()
    await user.clear(screen.getByLabelText('اكتبه تاني'))
    await user.type(screen.getByLabelText('اكتبه تاني'), 'Nour2026x')
    await user.click(screen.getByRole('button', { name: 'احفظ وادخل' }))

    expect(await screen.findByRole('heading', { level: 1, name: 'أهلًا يا نور' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/')
    expect(bodies).toEqual([
      { phone: '01012345678', password: 'Kx7mPq9rTz2w' },
      { current_password: 'Kx7mPq9rTz2w', new_password: 'Nour2026x' },
    ])
    expect(screen.queryByRole('link', { name: 'الموظفين' })).toBeNull() // sales staff: no admin section
  })

  it('a reload on the temporary password still lands on "choose your password" (and asks for the temporary one)', async () => {
    const { router } = renderStaff('/team', { as: NOUR })
    expect(await screen.findByLabelText('الباسورد المؤقت')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/first-password')
  })

  it('a wrong number or password: the API message at the top', async () => {
    const { user } = renderStaff('/login', {
      handlers: [http.post(`${API}/staff/auth/login`, () => apiError(401, 'bad_credentials', 'بيانات الدخول غلط.'))],
    })
    await user.type(await screen.findByLabelText('رقم الموبايل'), '01099999999')
    await user.type(screen.getByLabelText('الباسورد'), 'whatever1')
    await user.click(screen.getByRole('button', { name: 'دخول' }))
    expect(await screen.findByText('بيانات الدخول غلط.')).toBeInTheDocument()
  })
})

describe('الموظفين (admin)', () => {
  it('adds someone: the generated password is shown once, and the row joins the list', async () => {
    const added: unknown[] = []
    const hiba = member({ id: 'h1', full_name: 'هبة علي', phone: '01112223333', role: 'staff', status: 'must_change', last_login_at: null, is_me: false })
    const { user } = renderStaff('/team', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/team`, () => HttpResponse.json({ members: [member()] })),
        http.post(`${API}/staff/team`, async ({ request }) => {
          added.push(await request.json())
          return HttpResponse.json({ member: hiba, temporary_password: 'Kx7mPq9rTz2w' }, { status: 201 })
        }),
      ],
    })
    const list = await screen.findByRole('list', { name: 'الفريق' })
    expect(within(list).getByText('انت')).toBeInTheDocument()
    expect(within(list).queryByRole('button', { name: /مسح/ })).toBeNull() // no actions on your own account

    await user.click(screen.getByRole('button', { name: 'إضافة موظف' }))
    const dialog = screen.getByRole('dialog', { name: 'إضافة موظف' })
    await user.type(within(dialog).getByLabelText('الاسم'), 'هبة علي')
    await user.type(within(dialog).getByLabelText('رقم الموبايل (بيدخل بيه)'), '0111 222 3333')
    await user.click(within(dialog).getByRole('button', { name: 'أضف' }))

    const shown = await screen.findByRole('dialog', { name: 'اتضاف هبة علي' })
    expect(within(shown).getByLabelText('الباسورد المؤقت')).toHaveTextContent('Kx7mPq9rTz2w')
    expect(added).toEqual([{ full_name: 'هبة علي', phone: '0111 222 3333', role: 'staff' }])
    await user.click(within(shown).getByRole('button', { name: 'تمام، سلّمته' }))
    expect(screen.queryByText('Kx7mPq9rTz2w')).toBeNull() // gone for good
    expect(within(list).getByText('لسه مغيّرش الباسورد المؤقت')).toBeInTheDocument()
  })

  it('a new password for someone who forgot, after confirming; a refusal shows in the dialog', async () => {
    const nour = member({ id: 's1', full_name: 'نور حسن', phone: '01012345678', role: 'staff', is_me: false })
    const { user } = renderStaff('/team', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/team`, () => HttpResponse.json({ members: [member(), nour] })),
        http.post(`${API}/staff/team/s1/password`, () =>
          HttpResponse.json({ member: { ...nour, status: 'must_change' }, temporary_password: 'Ab3dEf5gH7jk' }),
        ),
        http.post(`${API}/staff/team/s1/disable`, () => apiError(503, 'unavailable', 'الخدمة مش متاحة دلوقتي.')),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'باسورد جديد' }))
    await user.click(screen.getByRole('button', { name: 'أيوه، اعمل باسورد جديد' }))
    const shown = await screen.findByRole('dialog', { name: 'باسورد جديد لـ نور حسن' })
    expect(within(shown).getByLabelText('الباسورد المؤقت')).toHaveTextContent('Ab3dEf5gH7jk')
    await user.click(within(shown).getByRole('button', { name: 'تمام، سلّمته' }))

    await user.click(screen.getByRole('button', { name: 'إيقاف' }))
    await user.click(screen.getByRole('button', { name: 'أيوه، أوقفه' }))
    expect(await screen.findByText('الخدمة مش متاحة دلوقتي.')).toBeInTheDocument()
  })

  it('sales staff opening /team go back home', async () => {
    const { router } = renderStaff('/team', { as: { ...NOUR, must_change_password: false } })
    expect(await screen.findByRole('heading', { level: 1, name: 'أهلًا يا نور' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/')
  })
})
