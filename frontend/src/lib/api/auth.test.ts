import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { API, server } from '@/test/server'

import { customerAuth, staffAuth } from './auth'
import { ApiClient } from './client'

const SARA = {
  id: '5b1f0c2e-8d0a-4f5e-9a51-2a3c8f1d7e60',
  full_name: 'سارة مصطفى',
  first_name: 'سارة',
  email: 'sara.mostafa@gmail.com',
  email_verified: true,
  phone: null,
  phone_verified: false,
  notify_channel: 'email',
  marketing_email: false,
  marketing_whatsapp: false,
}
const signedIn = { access_token: 'tok-sara', access_expires_at: '2026-11-21T20:15:00Z', token_type: 'Bearer', customer: SARA }

describe('customer auth', () => {
  it('login keeps the token, then /me uses it', async () => {
    server.use(
      http.post(`${API}/auth/login`, () => HttpResponse.json(signedIn)),
      http.get(`${API}/me`, ({ request }) =>
        request.headers.get('Authorization') === 'Bearer tok-sara'
          ? HttpResponse.json(SARA)
          : HttpResponse.json({ error: { code: 'unauthorized', message_ar: 'x' } }, { status: 401 }),
      ),
    )
    const api = new ApiClient({ site: 'web' })
    const auth = customerAuth(api)
    const done = await auth.login({ identifier: 'sara.mostafa@gmail.com', password: 'Daleel2026' }, 'turnstile-ok')
    expect(done.customer.first_name).toBe('سارة')
    expect(api.signedIn).toBe(true)
    expect((await auth.me()).email).toBe('sara.mostafa@gmail.com')
  })

  it('logout forgets the token even when the API is unreachable', async () => {
    server.use(
      http.post(`${API}/auth/verify`, () => HttpResponse.json(signedIn)),
      http.post(`${API}/auth/logout`, () => HttpResponse.error()),
    )
    const api = new ApiClient({ site: 'web' })
    const auth = customerAuth(api)
    await auth.verify({ contact: 'sara.mostafa@gmail.com', code: '481516' })
    await expect(auth.logout()).rejects.toMatchObject({ code: 'network' })
    expect(api.signedIn).toBe(false)
  })
})

describe('staff auth', () => {
  it('a temporary password is flagged at login', async () => {
    server.use(
      http.post(`${API}/staff/auth/login`, () =>
        HttpResponse.json({
          access_token: 'tok-nour',
          access_expires_at: '2026-11-21T20:15:00Z',
          token_type: 'Bearer',
          role: 'staff',
          first_name: 'نور',
          must_change_password: true,
        }),
      ),
    )
    const api = new ApiClient({ site: 'staff' })
    const done = await staffAuth(api).login({ phone: '01012345678', password: 'Temp1234' }, 'turnstile-ok')
    expect(done).toMatchObject({ role: 'staff', must_change_password: true })
    expect(api.signedIn).toBe(true)
  })
})
