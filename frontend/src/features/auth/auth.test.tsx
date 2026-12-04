// The auth pages as a person uses them: real routes, real forms, the API faked by MSW.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { API, server } from '@/test/server'
import { apiError, renderApp, SARA, signedIn } from '@/test/renderApp'

const SENT = { to: 's***@gmail.com', expires_in_s: 600, resend_after_s: 60 }

describe('signup', () => {
  it('register → code → signed in, with the API getting clean data', async () => {
    let body: unknown
    server.use(
      http.post(`${API}/auth/register`, async ({ request }) => {
        body = await request.json()
        return HttpResponse.json(SENT, { status: 202 })
      }),
      http.post(`${API}/auth/verify`, async ({ request }) => {
        const { contact, code } = (await request.json()) as { contact: string; code: string }
        return contact === 'sara.mostafa@gmail.com' && code === '481516'
          ? HttpResponse.json(signedIn())
          : apiError(422, 'code_invalid', 'الكود غلط.')
      }),
    )
    const { user, router } = renderApp('/register')

    await user.type(await screen.findByLabelText('اسمك'), '  سارة   مصطفى ')
    await user.type(screen.getByRole('textbox', { name: 'الإيميل' }), 'Sara.Mostafa@Gmail.com')
    await user.type(screen.getByLabelText(/الموبايل/), '٠١٠١٢٣٤٥٦٧٨')
    await user.type(screen.getByLabelText('الباسورد'), 'Daleel2026')
    await user.type(screen.getByLabelText('اكتب الباسورد تاني'), 'Daleel2026')
    await user.click(screen.getByLabelText(/ابعتولي العروض/))
    await user.click(screen.getByRole('button', { name: 'ابعتلي كود التأكيد' }))

    expect(await screen.findByRole('heading', { name: 'اكتب الكود' })).toBeInTheDocument()
    expect(screen.getByText('s***@gmail.com')).toBeInTheDocument()
    expect(body).toEqual({
      full_name: 'سارة مصطفى',
      email: 'sara.mostafa@gmail.com',
      phone: '+201012345678',
      password: 'Daleel2026',
      marketing_opt_in: true,
    })

    await user.keyboard('481516') // the first box has focus: typing the code completes it
    expect(await screen.findByText('أهلًا يا سارة')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/')
  })

  it('mistakes are caught on the page — nothing is sent', async () => {
    const { user } = renderApp('/register') // no /auth/register handler: a request would fail the test
    await user.type(await screen.findByRole('textbox', { name: 'الإيميل' }), 'sara@')
    await user.click(screen.getByRole('button', { name: 'ابعتلي كود التأكيد' }))
    expect(await screen.findByText('اكتب اسمك (من حرفين لـ 80 حرف).')).toBeInTheDocument()
    expect(screen.getByText('الإيميل مش مظبوط.')).toBeInTheDocument()
    expect(screen.getByText('الباسورد لازم يكون من 8 لـ 128 حرف.')).toBeInTheDocument()
  })

  it('a password typed differently the second time is caught before sending', async () => {
    const { user } = renderApp('/register') // no register handler: sending would fail the test
    await user.type(await screen.findByLabelText('اسمك'), 'سارة مصطفى')
    await user.type(screen.getByRole('textbox', { name: 'الإيميل' }), 'sara.mostafa@gmail.com')
    await user.type(screen.getByLabelText('الباسورد'), 'Daleel2026')
    await user.type(screen.getByLabelText('اكتب الباسورد تاني'), 'Daleel2062')
    await user.click(screen.getByRole('button', { name: 'ابعتلي كود التأكيد' }))
    expect(await screen.findByText('الباسوردين مش زي بعض، اكتبه تاني.')).toBeInTheDocument()
  })

  it('"قصدك gmail.com؟" fixes the email in one click', async () => {
    const { user } = renderApp('/register')
    const email = await screen.findByRole('textbox', { name: 'الإيميل' })
    await user.type(email, 'medowasef@gmial.com')
    await user.click(screen.getByRole('button', { name: 'medowasef@gmail.com' }))
    expect(email).toHaveValue('medowasef@gmail.com')
  })

  it('a wrong code shows the API message and empties the boxes', async () => {
    server.use(
      http.post(`${API}/auth/verify`, () =>
        apiError(422, 'code_invalid', 'الكود غلط. فاضل 4 محاولات.', { attempts_left: 4 }),
      ),
    )
    const { user } = renderApp('/verify', { state: { contact: 'sara.mostafa@gmail.com', sent: SENT } })
    await screen.findByRole('heading', { name: 'اكتب الكود' })
    await user.keyboard('111111')
    expect(await screen.findByRole('alert')).toHaveTextContent('الكود غلط. فاضل 4 محاولات.')
    expect(screen.getByLabelText('الرقم 1 من 6')).toHaveValue('')
    expect(screen.getByText(/تقدر تطلب كود تاني بعد/)).toHaveTextContent('1:00')
  })

  it('the code page opened directly goes back to the form', async () => {
    const { router } = renderApp('/verify')
    expect(await screen.findByRole('heading', { name: 'يلا نبدأ' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/register')
  })
})

describe('login', () => {
  it('a wrong password: the API message, at the top', async () => {
    server.use(http.post(`${API}/auth/login`, () => apiError(401, 'bad_credentials', 'بيانات الدخول غلط.')))
    const { user } = renderApp('/login')
    await user.type(await screen.findByLabelText('الإيميل أو الموبايل'), 'sara.mostafa@gmail.com')
    await user.type(screen.getByLabelText('الباسورد'), 'wrong-123')
    await user.click(screen.getByRole('button', { name: 'دخول' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('بيانات الدخول غلط.')
  })

  it('the "forgot password" link is next to the password box', async () => {
    const { user, router } = renderApp('/login')
    await user.click(await screen.findByRole('link', { name: 'نسيت الباسورد؟' }))
    expect(await screen.findByRole('heading', { name: 'ولا يهمك' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/forgot-password')
  })

  it('signing in returns to where they were heading', async () => {
    let identifier: unknown
    server.use(
      http.post(`${API}/auth/login`, async ({ request }) => {
        identifier = ((await request.json()) as { identifier: string }).identifier
        return HttpResponse.json(signedIn())
      }),
    )
    const { user, router } = renderApp('/login', { state: { from: '/units/C-121' } })
    const visited: string[] = []
    router.subscribe((s) => visited.push(s.location.pathname))
    await user.type(await screen.findByLabelText('الإيميل أو الموبايل'), '010 1234 5678')
    await user.type(screen.getByLabelText('الباسورد'), 'Daleel2026')
    await user.click(screen.getByRole('button', { name: 'دخول' }))
    await vi.waitFor(() => expect(visited[0]).toBe('/units/C-121')) // back to the unit they wanted
    expect(identifier).toBe('+201012345678')
  })

  it('a visitor sent here from a unit is told why, on login and on the register tab', async () => {
    const { user } = renderApp('/units/A-019') // a card tapped as a visitor
    const why = 'علشان تشوف تفاصيل الوحدة وتحجز معاينة، ادخل بحسابك أو اعمل حساب مجاني في دقيقة.'
    expect(await screen.findByRole('status')).toHaveTextContent(why)
    await user.click(screen.getByRole('link', { name: 'حساب جديد' }))
    expect(await screen.findByRole('status')).toHaveTextContent(why)
  })

  it('the reason fits where they were heading; coming on their own shows none', async () => {
    renderApp('/login', { state: { from: '/chat?claim=1' } })
    expect(await screen.findByRole('status')).toHaveTextContent('المحادثة اللي بدأتها مع دليل هتتنقل لحسابك')
  })

  it('no reason when they opened the login page themselves', async () => {
    renderApp('/login')
    expect(await screen.findByRole('heading', { name: 'أهلًا بيك تاني' })).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('someone already signed in skips the login page', async () => {
    const { router } = renderApp('/login', { as: SARA })
    expect(await screen.findByText('أهلًا يا سارة')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/')
  })
})

describe('forgot password', () => {
  it('forgot → code + new password → signed in', async () => {
    let reset: unknown
    server.use(
      http.post(`${API}/auth/password/forgot`, () => HttpResponse.json(SENT, { status: 202 })),
      http.post(`${API}/auth/password/reset`, async ({ request }) => {
        reset = await request.json()
        return HttpResponse.json(signedIn())
      }),
    )
    const { user } = renderApp('/forgot-password')
    await user.type(await screen.findByLabelText('الإيميل أو الموبايل'), 'Sara.Mostafa@gmail.com')
    await user.click(screen.getByRole('button', { name: 'ابعتلي الكود' }))

    expect(await screen.findByRole('heading', { name: 'باسورد جديد' })).toBeInTheDocument()
    await user.keyboard('481516')
    await user.type(screen.getByLabelText('الباسورد الجديد'), 'NewPass2026')
    await user.type(screen.getByLabelText('اكتب الباسورد الجديد تاني'), 'NewPass2026')
    await user.click(screen.getByRole('button', { name: 'غيّر الباسورد وادخل' }))

    expect(await screen.findByText('أهلًا يا سارة')).toBeInTheDocument()
    expect(reset).toEqual({ identifier: 'sara.mostafa@gmail.com', code: '481516', new_password: 'NewPass2026' })
  })

  it('a used-up code is shown under the boxes', async () => {
    server.use(http.post(`${API}/auth/password/reset`, () => apiError(422, 'code_exhausted', 'جرّبت كتير. اطلب كود جديد.')))
    const { user } = renderApp('/reset-password', { state: { contact: 'sara.mostafa@gmail.com', sent: SENT } })
    await screen.findByRole('heading', { name: 'باسورد جديد' })
    await user.keyboard('999999')
    await user.type(screen.getByLabelText('الباسورد الجديد'), 'NewPass2026')
    await user.type(screen.getByLabelText('اكتب الباسورد الجديد تاني'), 'NewPass2026')
    await user.click(screen.getByRole('button', { name: 'غيّر الباسورد وادخل' }))
    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('جرّبت كتير. اطلب كود جديد.')
    expect(within(screen.getByRole('group', { name: 'كود التأكيد' })).getByLabelText('الرقم 1 من 6')).toHaveValue('')
  })
})
