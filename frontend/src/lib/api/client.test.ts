import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { API, server } from '@/test/server'

import { ApiClient, type SessionEvent } from './client'
import { ApiError, NETWORK_MESSAGE, UNKNOWN_MESSAGE } from './errors'

const access = (token: string) => ({
  access_token: token,
  access_expires_at: '2026-11-21T20:15:00Z',
  token_type: 'Bearer' as const,
})
const refused = (code = 'unauthorized') =>
  HttpResponse.json({ error: { code, message_ar: 'لازم تدخل الأول.' } }, { status: 401 })

/** A client already signed in with token "t1", and every session event it emits. */
function signedIn() {
  const api = new ApiClient({ site: 'web', retryDelayMs: 1 })
  const events: SessionEvent[] = []
  api.subscribe((e) => events.push(e))
  api.setSession(access('t1'))
  return { api, events }
}

/** /me accepts only `token`; /refresh hands out `next` and counts the calls. */
function meAccepts(token: string, next = token) {
  const calls = { refresh: 0 }
  server.use(
    http.get(`${API}/me`, ({ request }) =>
      request.headers.get('Authorization') === `Bearer ${token}`
        ? HttpResponse.json({ first_name: 'سارة' })
        : refused(),
    ),
    http.post(`${API}/auth/refresh`, () => {
      calls.refresh++
      return HttpResponse.json(access(next))
    }),
  )
  return calls
}

describe('ApiClient', () => {
  it('sends the token, the captcha and the JSON body', async () => {
    let seen: Request | undefined
    server.use(
      http.post(`${API}/auth/register`, ({ request }) => {
        seen = request.clone()
        return HttpResponse.json({ to: 's***@gmail.com', expires_in_s: 600, resend_after_s: 60 }, { status: 202 })
      }),
    )
    const { api } = signedIn()
    const sent = await api.post('/auth/register', { full_name: 'سارة مصطفى' }, { captcha: 'turnstile-ok', auth: true })
    expect(sent).toEqual({ to: 's***@gmail.com', expires_in_s: 600, resend_after_s: 60 })
    expect(seen?.headers.get('X-Captcha-Token')).toBe('turnstile-ok')
    expect(seen?.headers.get('Authorization')).toBe('Bearer t1')
    expect(seen?.headers.get('Content-Type')).toBe('application/json')
    expect(await seen?.json()).toEqual({ full_name: 'سارة مصطفى' })
  })

  it('refreshes once on a 401 and sends the request again', async () => {
    const calls = meAccepts('t2')
    const { api, events } = signedIn()
    await expect(api.get('/me', { auth: true })).resolves.toEqual({ first_name: 'سارة' })
    expect(calls.refresh).toBe(1)
    expect(events).toEqual(['signed-in']) // a silent refresh is not news
  })

  it('shares ONE refresh between requests that fail together', async () => {
    const calls = meAccepts('t2')
    const { api } = signedIn()
    const results = await Promise.all(Array.from({ length: 5 }, () => api.get('/me', { auth: true })))
    expect(results).toHaveLength(5)
    expect(calls.refresh).toBe(1) // a refresh token used twice = stolen, for the API
  })

  it('restores the session after a page reload (no token yet)', async () => {
    const calls = meAccepts('t9')
    const api = new ApiClient({ site: 'web' })
    expect(api.signedIn).toBe(false)
    await api.get('/me', { auth: true })
    expect(calls.refresh).toBe(1)
    expect(api.signedIn).toBe(true)
  })

  it('asks again once when another tab refreshed first', async () => {
    let calls = 0
    server.use(
      http.post(`${API}/auth/refresh`, () => (++calls === 1 ? refused('refresh_retry') : HttpResponse.json(access('t3')))),
    )
    const { api } = signedIn()
    await expect(api.refresh()).resolves.toBe(true)
    expect(calls).toBe(2)
  })

  it('a refused refresh ends the session and says so once', async () => {
    server.use(
      http.get(`${API}/me`, () => refused()),
      http.post(`${API}/auth/refresh`, () => refused()),
    )
    const { api, events } = signedIn()
    const error = await api.get('/me', { auth: true }).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 401, code: 'unauthorized', message: 'انتهت جلستك، ادخل تاني.' })
    expect(api.signedIn).toBe(false)
    expect(events).toEqual(['signed-in', 'expired'])
  })

  it('a guest with no cookie is just a guest (not "expired")', async () => {
    server.use(http.post(`${API}/auth/refresh`, () => refused()))
    const api = new ApiClient({ site: 'web' })
    const events: SessionEvent[] = []
    api.subscribe((e) => events.push(e))
    await expect(api.refresh()).resolves.toBe(false)
    expect(events).toEqual([])
  })

  it('a struggling API does not log anyone out', async () => {
    server.use(
      http.get(`${API}/me`, () => refused()),
      http.post(`${API}/auth/refresh`, () => HttpResponse.text('<html>Bad Gateway</html>', { status: 502 })),
    )
    const { api, events } = signedIn()
    await expect(api.get('/me', { auth: true })).rejects.toMatchObject({ status: 502, message: UNKNOWN_MESSAGE })
    expect(api.signedIn).toBe(true)
    expect(events).toEqual(['signed-in'])
  })

  it('turns the API error shape into ApiError with its details', async () => {
    server.use(
      http.post(`${API}/auth/otp/resend`, () =>
        HttpResponse.json(
          { error: { code: 'rate_limited', message_ar: 'استنى 42 ثانية وبعدين اطلب كود تاني.', retry_after_s: 42 } },
          { status: 429 },
        ),
      ),
      http.post(`${API}/auth/verify`, () =>
        HttpResponse.json(
          { error: { code: 'code_invalid', message_ar: 'الكود غلط. فاضل 3 محاولات.', attempts_left: 3 } },
          { status: 422 },
        ),
      ),
    )
    const api = new ApiClient({ site: 'web' })
    await expect(api.post('/auth/otp/resend', { contact: 'x' })).rejects.toMatchObject({
      status: 429,
      code: 'rate_limited',
      retryAfterS: 42,
    })
    await expect(api.post('/auth/verify', {})).rejects.toMatchObject({ code: 'code_invalid', attemptsLeft: 3 })
  })

  it('no network → status 0 with an Arabic message', async () => {
    server.use(http.post(`${API}/auth/login`, () => HttpResponse.error()))
    const api = new ApiClient({ site: 'web' })
    await expect(api.post('/auth/login', {})).rejects.toMatchObject({ status: 0, code: 'network', message: NETWORK_MESSAGE })
  })

  it('204 → undefined, and staff use their own refresh endpoint', async () => {
    let staffRefreshed = false
    server.use(
      http.post(`${API}/staff/auth/refresh`, () => {
        staffRefreshed = true
        return HttpResponse.json(access('s1'))
      }),
      http.post(`${API}/staff/auth/password`, () => new HttpResponse(null, { status: 204 })),
    )
    const api = new ApiClient({ site: 'staff' })
    await expect(api.post('/staff/auth/password', {}, { auth: true })).resolves.toBeUndefined()
    expect(staffRefreshed).toBe(true)
  })
})