// Mount the REAL customer site (same routes, same pages) in a memory router, with a fresh API client.
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse, type RequestHandler } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'

import { routes } from '@/app/routes'
import { SessionProvider } from '@/app/SessionProvider'
import { ApiClient, customerAuth, type Customer } from '@/lib/api'

import { API, server } from './server'
import { card, FILTERS, page, profile } from './units'

export const SARA: Customer = {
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

export const signedIn = (customer: Customer = SARA) => ({
  access_token: 'tok-sara',
  access_expires_at: '2026-11-21T20:15:00Z',
  token_type: 'Bearer' as const,
  customer,
})

export const apiError = (status: number, code: string, message_ar: string, extra: object = {}) =>
  HttpResponse.json({ error: { code, message_ar, ...extra } }, { status })

/** Input: the path to open (a query string is fine), router state for it, whether a session cookie is already there (`as`),
 *  whether the API answers its health check, and the test's own API answers (`handlers`). */
type Options = { state?: unknown; as?: Customer; apiUp?: boolean; handlers?: RequestHandler[] }

export function renderApp(path: string, { state, as, apiUp = true, handlers = [] }: Options = {}) {
  server.use(
    http.get(`${API}/health`, () => (apiUp ? HttpResponse.json({ status: 'ok' }) : HttpResponse.error())),
    as
      ? http.post(`${API}/auth/refresh`, () => HttpResponse.json(signedIn(as)))
      : http.post(`${API}/auth/refresh`, () => apiError(401, 'unauthorized', 'لازم تدخل الأول.')), // a guest
    http.get(`${API}/me`, () => (as ? HttpResponse.json(as) : apiError(401, 'unauthorized', 'x'))),
    // the home page lists units: a small default list (tests about the units page add their own answers)
    http.get(`${API}/units/filters`, () => HttpResponse.json(FILTERS)),
    http.get(`${API}/units`, () => HttpResponse.json(page([card()]))),
    http.get(`${API}/units/:code`, () => HttpResponse.json(profile())), // after /filters: that one wins
    http.get(`${API}/chat/conversations`, () => HttpResponse.json({ conversations: [] })), // the chat's list: empty
    http.get(`${API}/chat/guest`, () => apiError(404, 'not_found', 'مفيش محادثة لسه.')), // no visitor message yet
    http.get(`${API}/me/favorites/codes`, () => HttpResponse.json({ codes: [] })), // no hearts filled
    http.get(`${API}/recommendations/home`, () => HttpResponse.json({ personalized: !!as, rows: [] })), // no rows yet
    http.get(`${API}/units/:code/similar`, () => HttpResponse.json({ cards: [] })), // a unit with nothing like it
    http.post(`${API}/me/events`, () => HttpResponse.json({ recorded: 0 })), // tracking: tests that care add their own
  )
  server.use(...handlers) // the test's own answers: added last, so they win over the defaults above
  const api = new ApiClient({ site: 'web', retryDelayMs: 1 })
  const url = new URL(path, 'http://localhost') // "/units?type=duplex" → its path and its query
  const router = createMemoryRouter(routes, { initialEntries: [{ pathname: url.pathname, search: url.search, state }] })
  const user = userEvent.setup()
  render(
    <SessionProvider auth={customerAuth(api)}>
      <RouterProvider router={router} />
    </SessionProvider>,
  )
  return { api, router, user }
}
