// A fake API for tests (MSW): it answers the page's real fetch calls, so the code under test is the real code.
// Each test adds the answers it needs with server.use(...); an unexpected request fails the test.
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'

/** The page's origin in tests (jsdom) — handlers match `${API}/auth/login` etc. */
export const API = 'http://localhost:3000/api/v1'

// Asked by every signed-in chat page: answered "no voice right now" unless a test says otherwise (server.use wins).
const voiceOff = http.get(`${API}/chat/voice`, () =>
  HttpResponse.json({ error: { code: 'voice_unavailable', message_ar: 'الصوت مش متاح دلوقتي.' } }, { status: 503 }),
)

// Asked by the header for a signed-in customer, and by the team's menu: nothing unread / waiting unless a test says so.
// The project picker (staff pages): just the main project, ready, unless a test says otherwise (batch P1).
export const MAIN_PROJECT = { code: 'DALEEL', name: 'دليل', market: 'sale', market_ar: 'تمليك', place_ar: 'القاهرة · القاهرة الجديدة', ready: true, takes_listings: true, why_not_ar: null, main: true }
const projectsQuiet = http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT]))

const supportQuiet = [
  http.get(`${API}/support/unread`, () => HttpResponse.json({ unread: 0 })),
  http.get(`${API}/staff/support/count`, () => HttpResponse.json({ waiting: 0 })),
]

// A project's layouts (the new-unit form's 3D tour, batch T3): none, unless a test says otherwise.
const noLayouts = http.get(`${API}/staff/projects/:code/layouts`, () => HttpResponse.json([]))

// "المشاريع" (the home page's 3D section asks on every visit, batch M1): none, unless a test says otherwise.
const noProjects = http.get(`${API}/projects`, () => HttpResponse.json([]))

export const server = setupServer(voiceOff, ...supportQuiet, projectsQuiet, noLayouts, noProjects)
