// auth: 'optional' — a page anyone may see, shaped for a signed-in customer (the home rows, "الأنسب ليك").
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { API, server } from '@/test/server'

import { ApiClient } from './client'

const access = (token: string) => ({ access_token: token, access_expires_at: '2026-11-21T20:15:00Z', token_type: 'Bearer' as const })

/** /recommendations/home: answers with the token it got (or "none"); `refuse` = this token has expired. */
function home(refuse: string | null = null) {
  const calls = { refresh: 0 }
  server.use(
    http.get(`${API}/recommendations/home`, ({ request }) => {
      const auth = request.headers.get('Authorization')
      if (refuse && auth === `Bearer ${refuse}`) return HttpResponse.json({ error: { code: 'unauthorized', message_ar: 'x' } }, { status: 401 })
      return HttpResponse.json({ got: auth ?? 'none' })
    }),
    http.post(`${API}/auth/refresh`, () => {
      calls.refresh++
      return HttpResponse.json({ error: { code: 'unauthorized', message_ar: 'x' } }, { status: 401 })
    }),
  )
  return calls
}

describe("ApiClient auth: 'optional'", () => {
  it('a visitor: asked without a token, and no sign-in attempt on the way', async () => {
    const calls = home()
    const api = new ApiClient({ site: 'web' })
    await expect(api.get('/recommendations/home', { auth: 'optional' })).resolves.toEqual({ got: 'none' })
    expect(calls.refresh).toBe(0)
  })

  it('signed in: the token goes; a session that ended on the way is answered as a visitor', async () => {
    home('old')
    const api = new ApiClient({ site: 'web', retryDelayMs: 1 })
    api.setSession(access('t1'))
    await expect(api.get('/recommendations/home', { auth: 'optional' })).resolves.toEqual({ got: 'Bearer t1' })

    const calls = home('t1') // t1 expired, and the refresh is refused
    await expect(api.get('/recommendations/home', { auth: 'optional' })).resolves.toEqual({ got: 'none' })
    expect(calls.refresh).toBe(1)
    expect(api.signedIn).toBe(false)
  })
})
