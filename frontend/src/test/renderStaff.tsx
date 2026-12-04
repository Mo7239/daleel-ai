// Mount the team dashboard in a test: its routes in a memory router, a fresh staff client, MSW defaults for the
// session (a live staff cookie or none) and the menu's request counts. The test's own handlers win.
import { render } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse, type RequestHandler } from 'msw'
import { createMemoryRouter, RouterProvider } from 'react-router'

import { ApiClient, staffAuth, type StaffMe } from '@/lib/api'
import { staffRoutes } from '@/staff/routes'
import { StaffSessionProvider } from '@/staff/StaffSessionProvider'

import { apiError } from './renderApp'
import { API, server } from './server'

export const ADMIN: StaffMe = { id: 'a1', full_name: 'محمد واصف', phone: '01000000001', role: 'admin', must_change_password: false }
export const NOUR: StaffMe = { id: 's1', full_name: 'نور حسن', phone: '01012345678', role: 'staff', must_change_password: true }
export const STAFF_TOKEN = { access_token: 'tok-staff', access_expires_at: '2026-11-25T20:15:00Z', token_type: 'Bearer' as const }

/** `as` = a live staff cookie already there (and who /staff/me says it is). */
export function renderStaff(path: string, { as, handlers = [] }: { as?: StaffMe; handlers?: RequestHandler[] } = {}) {
  server.use(
    http.post(`${API}/staff/auth/refresh`, () => (as ? HttpResponse.json(STAFF_TOKEN) : apiError(401, 'unauthorized', 'x'))),
    http.get(`${API}/staff/me`, () => (as ? HttpResponse.json(as) : apiError(401, 'unauthorized', 'x'))),
    http.get(`${API}/staff/requests/counts`, () => HttpResponse.json({ waiting: 0, mine: 0, team: 0, stale: 0 })),
    http.get(`${API}/staff/reminders/agenda`, () => HttpResponse.json({ late: [], today: [], soon: [], due_now: 0 })),
    http.get(`${API}/staff/prices/counts`, () => HttpResponse.json({ pending: 0, expiring: 0 })),
    http.get(`${API}/staff/offers/counts`, () => HttpResponse.json({ pending: 0 })),
  )
  server.use(...handlers) // the test's own answers win over the defaults above
  const auth = staffAuth(new ApiClient({ site: 'staff', retryDelayMs: 1 }))
  const router = createMemoryRouter(staffRoutes, { initialEntries: [path] })
  render(
    <StaffSessionProvider auth={auth}>
      <RouterProvider router={router} />
    </StaffSessionProvider>,
  )
  return { router, user: userEvent.setup() }
}
