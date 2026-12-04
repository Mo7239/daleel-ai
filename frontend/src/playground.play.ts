// Your playground (the frontend's test.py): prints every step so you SEE what goes in and comes out.
// Run:  npm run playground        (not part of npm test; the API here is the fake one, MSW)
import { http, HttpResponse } from 'msw'
import { describe, it } from 'vitest'

import { customerAuth } from '@/lib/api/auth'
import { ApiClient } from '@/lib/api/client'
import { ApiError } from '@/lib/api/errors'
import { suggestEmail } from '@/lib/validation/emailTypos'
import { egyptianMobile, identifierField, toLatinDigits } from '@/lib/validation/fields'
import { registerSchema } from '@/lib/validation/forms'
import { deliveryText, floorLong, floorText, money, monthYear, PRICE_UPDATING, STATUS_AR, unitTitle } from '@/components/units/format'
import { activeCount, pageNumbers, parseQuery, toApiParams, toSearch, withFilter } from '@/features/units/query'
import { unitsApi } from '@/lib/api/units'
import { card, FILTERS, page, profile } from '@/test/units'
import { icsTime, viewingIcs } from '@/features/booking/ics'
import { bookingsApi } from '@/lib/api/bookings'
import { chatApi } from '@/lib/api/chat'
import { parseBlock } from '@/lib/api/sse'
import { shownChars } from '@/features/chat/reveal'
import { grouped, shortTime } from '@/features/chat/time'
import { unitDraft } from '@/features/chat/starters'
import { claimGuestChat, hasGuestChat, markGuestChat } from '@/features/chat/guestClaim'
import { at, availability, viewing } from '@/test/bookings'
import { API, server } from '@/test/server'

const show = (label: string, value: unknown) => console.log(`\n ${label}\n`, value)

// ===================== lib/api: client + auth =====================
describe('playground: lib/api', () => {
  it('walks through a whole session', async () => {
    let refreshCalls = 0
    let validToken = 'tok-1'
    server.use(
      http.post(`${API}/auth/login`, async ({ request }) => {
        show('the API received (login body)', await request.json())
        show('captcha header', request.headers.get('X-Captcha-Token'))
        return HttpResponse.json({
          access_token: 'tok-1',
          access_expires_at: '2026-11-21T20:15:00Z',
          token_type: 'Bearer',
          customer: { first_name: 'سارة', email: 'sara.mostafa@gmail.com' },
        })
      }),
      http.get(`${API}/me`, ({ request }) => {
        const sent = request.headers.get('Authorization')
        show('/me got Authorization', sent)
        return sent === `Bearer ${validToken}`
          ? HttpResponse.json({ first_name: 'سارة', email_verified: true })
          : HttpResponse.json({ error: { code: 'unauthorized', message_ar: 'لازم تدخل الأول.' } }, { status: 401 })
      }),
      http.post(`${API}/auth/refresh`, () => {
        refreshCalls++
        return HttpResponse.json({ access_token: 'tok-2', access_expires_at: '2026-11-21T20:30:00Z', token_type: 'Bearer' })
      }),
      http.post(`${API}/auth/otp/resend`, () =>
        HttpResponse.json(
          { error: { code: 'rate_limited', message_ar: 'استنى 42 ثانية وبعدين اطلب كود تاني.', retry_after_s: 42 } },
          { status: 429 },
        ),
      ),
    )

    const api = new ApiClient({ site: 'web' })
    api.subscribe((event) => show('session event', event))
    const auth = customerAuth(api)

    show('signed in before login?', api.signedIn)
    const done = await auth.login({ identifier: 'sara.mostafa@gmail.com', password: 'Daleel2026' }, 'turnstile-ok')
    show('login returned', done)
    show('signed in after login?', api.signedIn)

    show('/me with the fresh token', await auth.me())

    validToken = 'tok-2' // 15 minutes later: tok-1 expired
    const five = await Promise.all([auth.me(), auth.me(), auth.me(), auth.me(), auth.me()])
    show('5 requests after expiry → answers', five.length)
    show('…and how many refreshes they needed', refreshCalls)

    try {
      await auth.resend({ contact: 'sara.mostafa@gmail.com' }, 'turnstile-ok')
    } catch (e) {
      if (e instanceof ApiError) {
        show('ApiError fields', { status: e.status, code: e.code, message: e.message, retryAfterS: e.retryAfterS })
      }
    }
  })
})

// ===================== lib/validation: fields + forms + email typos =====================
describe('playground: lib/validation', () => {
  it('shows what each rule turns the input into', () => {
    show('toLatinDigits("٠١٠١٢٣٤٥٦٧٨")', toLatinDigits('٠١٠١٢٣٤٥٦٧٨'))
    for (const raw of ['01012345678', '+20 122-345-6789', '٠١١١٢٣٤٥٦٧٨', '0225551234']) {
      show(`egyptianMobile("${raw}")`, egyptianMobile(raw))
    }
    for (const raw of ['  Medo.Wasef@Gmail.com ', '010 1234 5678', 'sara@']) {
      const r = identifierField.safeParse(raw)
      show(`identifier "${raw}"`, r.success ? { ok: r.data } : { error: r.error.issues[0]?.message })
    }

    const good = registerSchema.safeParse({
      full_name: '  محمد   واصف ',
      email: 'MedoWasef@Gmail.com',
      phone: '٠١٠١٢٣٤٥٦٧٨',
      password: 'Daleel2026',
      marketing_opt_in: true,
    })
    show('register form → API body', good.success ? good.data : good.error.issues)

    const bad = registerSchema.safeParse({ full_name: 'م', email: 'medo@', phone: '123', password: '12345678', marketing_opt_in: false })
    show(
      'register form with mistakes → one message per field',
      bad.error?.issues.map((i) => ({ field: i.path.join('.'), message: i.message })),
    )

    for (const typed of ['medowasef@gmial.com', 'sara@hotmial.com', 'sara@zawolf.ai']) {
      show(`suggestEmail("${typed}")`, suggestEmail(typed))
    }
  })
})

// ===================== units page (3-a): the URL, what the API gets, how a card is written =====================
describe('playground: units page', () => {
  it('shows the URL ⇄ query ⇄ API translation and the card texts', async () => {
    const typed = new URLSearchParams('type=apartment_3br&price_max=9500000&floor=mid&garden=1&sort=random&page=-2')
    const q = parseQuery(typed)
    show('URL someone typed', typed.toString())
    show('parseQuery → (sort=random and page=-2 dropped)', q)
    show('toSearch(q) → the page URL', toSearch(q).toString())
    show('toApiParams(q) → /api/v1/units?', toApiParams(q).toString())
    show('activeCount(q) → the "الفلاتر · N" button', activeCount(q))
    show('withFilter(page 4, garden off) → back to page 1', withFilter({ ...q, page: 4 }, { garden: false }))
    for (const [p, n] of [[1, 3], [6, 12], [9, 9]] as const) show(`pageNumbers(${p}, ${n})`, pageNumbers(p, n))

    const a019 = card()
    show('a card from the API (UnitCard)', a019)
    show('unitTitle / money / deliveryText / floorText', [unitTitle(a019), money(a019.price_egp ?? 0), deliveryText(a019), floorText(a019.floor)])
    show('monthYear("2029-06-30")', monthYear('2029-06-30'))
    show('deliveryText(not ready, 2027-12-31)', deliveryText({ ready_now: false, delivery: '2027-12-31' }))

    server.use(
      http.get(`${API}/units`, ({ request }) => {
        show('the API received (query)', new URL(request.url).searchParams.toString())
        return HttpResponse.json(page([a019], { total: 48, pages: 4 }))
      }),
      http.get(`${API}/units/filters`, () => HttpResponse.json(FILTERS)),
    )
    const api = unitsApi(new ApiClient({ site: 'web' }))
    const got = await api.list(toApiParams(q))
    show('list() returned → total / pages / first code', [got.total, got.pages, got.items[0]?.code])
    show('filters() → the type chips', (await api.filters()).unit_types)
  })
})

// ===================== unit page (3-b): what GET /units/{code} sends and how the page writes it =====================
describe('playground: unit page', () => {
  it('shows a unit page answer, its plans, and the texts for every status', async () => {
    server.use(
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ access_token: 'tok-sara', access_expires_at: '2026-11-22T20:15:00Z', token_type: 'Bearer' })),
      http.get(`${API}/units/:code`, ({ params, request }) => {
        show('the API received', { code: params.code, authorization: request.headers.get('Authorization') })
        return HttpResponse.json(profile())
      }),
    )
    const api = unitsApi(new ApiClient({ site: 'web' }))
    const unit = await api.profile('A-019')
    show('profile → the page header', [unitTitle(unit.card), `${unit.card.phase_ar} · عمارة ${unit.building} · ${floorLong(unit.card.floor)}`])
    show('profile → construction', `${unit.construction_ar} ${unit.construction_pct}%`)
    show('profile → photos (first two)', unit.photos.slice(0, 2))
    for (const plan of unit.plans) {
      show(`plan ${plan.code}`, plan.installments_count === 0
        ? `${plan.name_ar}: ${money(plan.net_price_egp)} ج.م (خصم ${plan.discount_pct}%)`
        : `${plan.name_ar}: مقدم ${money(plan.down_payment_egp)} · ${plan.installments_count} قسط ${plan.frequency_ar} × ${money(plan.installment_egp)}`)
    }
    for (const f of [0, 1, 4, 10, 12]) show(`floorLong(${f})`, floorLong(f))
    show('no price, available', PRICE_UPDATING)
    show('status texts', STATUS_AR)
  })
})

// ===================== booking (3-c): the calendar the API sends, a booking, the calendar file =====================
describe('playground: booking a viewing', () => {
  it('shows the calendar days, a day\'s times, a booking reply, and the .ics file', async () => {
    const cal = availability()
    show('availability → days (date, label, state, free)', cal.days.map((d) => [d.day, d.label_ar, d.state, d.free_count]))
    show('availability → the 3rd of December, its times', cal.days[2]?.slots.map((s) => [s.label_ar, s.state, s.reason_ar]))

    server.use(
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ access_token: 'tok-sara', access_expires_at: '2026-11-22T20:15:00Z', token_type: 'Bearer' })),
      http.post(`${API}/bookings`, async ({ request }) => {
        show('the API received (booking)', await request.json())
        return HttpResponse.json({ booked: true, result: 'booked', message_ar: 'تمام، معاينتك السبت 5 ديسمبر الساعة 1 الضهر.', viewing: viewing({ starts_at: at(5, 13), when_ar: 'السبت 5 ديسمبر الساعة 1 الضهر' }), alternatives: [], replayed: false }, { status: 201 })
      }),
    )
    const reply = await bookingsApi(new ApiClient({ site: 'web' })).book({ unit_code: 'A-019', starts_at: at(5, 13), idempotency_key: 'a1b2c3d4e5f60718' })
    show('book() returned', reply)
    show('icsTime(at(5, 13))', icsTime(at(5, 13)))
    show('the .ics file', viewingIcs(reply.viewing!, 'شقة 3 غرف بجنينة', cal.place_ar, new Date('2026-11-22T10:00:00Z')))
  })
})

// ===================== chat (4): the stream, the typing speed, the conversations list =====================
describe('playground: the chat page', () => {
  it('reads a streamed turn, shows the typing speed, groups the conversations', async () => {
    show('parseBlock(status)', parseBlock('event: status\ndata: {"key":"search_units","text":"بدوّرلك على وحدات تناسبك…"}'))
    show('parseBlock(ping)', parseBlock(': ping'))

    const stream = [
      'event: status\ndata: {"key":"search_units","text":"بدوّرلك على وحدات تناسبك…"}\n\n',
      ': ping\n\n',
      'event: reply\ndata: {"conversation_id":"c-1","message_id":7,"text":"عندنا **وحدتين**","cards":[],"suggestions":["وريني خطط السداد"],"awaiting_confirmation":false,"is_new_conversation":true}\n\n',
    ].join('')
    server.use(
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ access_token: 'tok-sara', access_expires_at: '2026-11-22T20:15:00Z', token_type: 'Bearer' })),
      http.post(`${API}/chat/messages`, async ({ request }) => {
        show('the API received (chat)', await request.json())
        return new HttpResponse(stream, { headers: { 'Content-Type': 'text/event-stream' } })
      }),
    )
    for await (const event of chatApi(new ApiClient({ site: 'web' })).send({ conversation_id: null, text: 'عايز شقة 3 أوض' })) {
      show(`event ${event.type}`, event)
    }

    for (const ms of [0, 500, 1000, 2500]) show(`typing: 100 chars after ${ms} ms`, shownChars(100, ms))
    for (const ms of [500, 2500]) show(`typing: 1000 chars after ${ms} ms`, shownChars(1000, ms))

    const now = new Date(2026, 10, 22, 15, 0)
    const rows = [
      { id: 'a', title: 'شقة 3 أوض في حدود 5 مليون', last_message_at: new Date(2026, 10, 22, 10, 42).toISOString() },
      { id: 'b', title: 'خطط السداد', last_message_at: new Date(2026, 10, 21, 20, 0).toISOString() },
      { id: 'c', title: 'معاينة A-019', last_message_at: new Date(2026, 9, 5).toISOString() },
    ]
    show('the sidebar groups', grouped(rows, now).map(([g, items]) => [g, items.map((r) => `${r.title} · ${shortTime(r.last_message_at, now)}`)]))
    show('from a unit page, the box starts with', unitDraft('A-019'))
  })
})

// ===================== visitor (2-c): one message without an account, then it moves to the account =====================
describe('playground: a visitor asks Daleel', () => {
  it('sends one message as a visitor, is refused a second, then claims it after signing in', async () => {
    let sent = 0
    server.use(
      http.post(`${API}/chat/guest/messages`, async ({ request }) => {
        sent += 1
        show(`the API received (visitor message ${sent})`, { body: await request.json(), authorization: request.headers.get('Authorization') })
        if (sent > 1) return HttpResponse.json({ error: { code: 'sign_up_required', message_ar: 'علشان تكمّل مع دليل اعمل حساب مجاني في دقيقة.' } }, { status: 403 })
        const reply = { conversation_id: 'c-9', message_id: 2, text: 'عندنا دوبلكس في المرحلة التانية.', cards: [], suggestions: [], awaiting_confirmation: false, is_new_conversation: true }
        return new HttpResponse(`event: reply\ndata: ${JSON.stringify(reply)}\n\n`, { headers: { 'Content-Type': 'text/event-stream' } })
      }),
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ access_token: 'tok-sara', access_expires_at: '2026-11-25T20:15:00Z', token_type: 'Bearer' })),
      http.post(`${API}/chat/claim`, () => HttpResponse.json({ conversation_id: 'c-9' })),
    )
    const chat = chatApi(new ApiClient({ site: 'web' }))
    for await (const event of chat.guestSend('عندكم دوبلكس؟', null)) show(`visitor event ${event.type}`, event)
    try {
      for await (const event of chat.guestSend('طب بكام؟', null)) show('never here', event)
    } catch (e) {
      show('second message → ApiError', e instanceof ApiError ? { status: e.status, code: e.code, message: e.message } : e)
    }
    markGuestChat()
    show('mark kept for after signing in', hasGuestChat())
    show('claimGuestChat() → the conversation that moved', await claimGuestChat(chat))
    show('mark after the claim', hasGuestChat())
  })
})

// ===================== why the login page opened (a visitor sent there from a unit or the chat) =====================
import { whyAccount } from '@/features/auth/flow' // this section's own import (imports work anywhere at the top level)

describe('playground: why sign in', () => {
  it('shows the note above the login form for each place a visitor was heading', () => {
    for (const from of ['/units/A-019', '/chat?claim=1', '/chat/0d6c5b8e', '/units', '/']) show(`whyAccount('${from}')`, whyAccount(from))
  })
})

// ===================== my pages (5-a): حجوزاتي, المفضلة, طلباتي — what the API answers, as the pages read it =====================
import { meApi } from '@/lib/api/me' // this section's own import (imports work anywhere at the top level)

describe('playground: my pages', () => {
  it('lists viewings, toggles a heart, withdraws a request', async () => {
    let favorites: string[] = []
    server.use(
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ access_token: 'tok-sara', access_expires_at: '2026-11-25T20:15:00Z', token_type: 'Bearer' })),
      http.get(`${API}/me/viewings`, () =>
        HttpResponse.json({
          upcoming: [{ code: 'B-4K9Q2M', unit: null, unit_code: 'A-019', starts_at: '2026-12-05T13:00:00+02:00', when_ar: 'السبت 5 ديسمبر الساعة 1 الضهر', minutes: 60, place_ar: 'مركز مبيعات دليل', status: 'booked', status_ar: 'متأكدة', can_cancel: true, can_change: true, change_note_ar: null }],
          past: [],
          cutoff_ar: 'بساعتين',
        }),
      ),
      http.put(`${API}/me/favorites/:code`, ({ params }) => {
        favorites = [String(params.code), ...favorites]
        return HttpResponse.json({ codes: favorites })
      }),
      http.delete(`${API}/me/favorites/:code`, ({ params }) => {
        favorites = favorites.filter((c) => c !== params.code)
        return HttpResponse.json({ codes: favorites })
      }),
      http.post(`${API}/me/requests/:code/cancel`, ({ params }) => HttpResponse.json({ message_ar: `تمام، لغينا الطلب ${String(params.code)}، ومحدش هيكلمك بخصوصه.` })),
    )
    const me = meApi(new ApiClient({ site: 'web' }))
    const page = await me.viewings()
    show('viewings → upcoming (code, when, can change?)', page.upcoming.map((v) => [v.code, v.when_ar, v.can_change]))
    show('viewings → the rule', `تلغي في أي وقت، وتغيّر الميعاد قبلها ${page.cutoff_ar}`)
    show('addFavorite(A-019) → codes', await me.addFavorite('A-019'))
    show('addFavorite(B-418) → codes', await me.addFavorite('B-418'))
    show('removeFavorite(A-019) → codes', await me.removeFavorite('A-019'))
    show('cancelRequest(T-7F3K9Q)', await me.cancelRequest('T-7F3K9Q'))
  })
})

// ===================== بياناتي (5-b): the forms' output (= the API body) and how a device is named =====================
import { deviceName } from '@/features/me/devices' // this section's own imports (imports work anywhere at the top level)
import { accountPasswordSchema, profileSchema } from '@/lib/validation/forms'

describe('playground: my account', () => {
  it('shows what the forms send and the devices list names', () => {
    show('profileSchema → the PATCH /me/profile body', profileSchema.parse({ full_name: '  سارة   أحمد ', phone: '010 9875 8454' }))
    show('profileSchema → no number', profileSchema.safeParse({ full_name: 'سارة', phone: '' }).error?.issues.map((i) => i.message))
    show('accountPasswordSchema → the POST /me/password body', accountPasswordSchema.parse({ current_password: 'Daleel2026', new_password: 'Better2027', new_password_confirm: 'Better2027' }))
    show('accountPasswordSchema → same as now', accountPasswordSchema.safeParse({ current_password: 'Daleel2026', new_password: 'Daleel2026', new_password_confirm: 'Daleel2026' }).error?.issues.map((i) => i.message))
    for (const ua of ['Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36', 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile Safari/604.1', null]) {
      show(`deviceName(${ua ? ua.slice(0, 30) + '…' : 'null'})`, deviceName(ua))
    }
  })
})

// ===================== recommendations (R2): the filter event, the sorts per person, the event queue =====================
import { filterEvent as r2FilterEvent, parseQuery as r2ParseQuery, sortsFor } from '@/features/units/query' // this section's own imports
import { EventQueue } from '@/lib/tracking/queue'

describe('playground: recommendations (R2)', () => {
  it('shows what the units page records and how the queue batches', async () => {
    const q = r2ParseQuery(new URLSearchParams('type=apartment_2br&price_max=6500000&ready=1'), 'for_you')
    show('parseQuery(…, signed in) → sort', q.sort)
    show('parseQuery(sort=for_you, a visitor) → sort', r2ParseQuery(new URLSearchParams('sort=for_you')).sort)
    show('filterEvent(q) → the event sent', r2FilterEvent(q))
    show('filterEvent(no filters) →', r2FilterEvent(r2ParseQuery(new URLSearchParams(''))))
    show('sortsFor(visitor) →', sortsFor(false).map(([, label]) => label))
    show('sortsFor(customer) →', sortsFor(true).map(([, label]) => label))

    const sent: unknown[] = []
    const queue = new EventQueue(async (events, keepalive) => void sent.push({ count: events.length, keepalive, events }))
    queue.setEnabled(true)
    queue.add({ kind: 'impression', unit_code: 'B-203', surface: 'home:for_you', position: 0, reason: 'شقة غرفتين في حدود ميزانيتك' })
    queue.add({ kind: 'impression', unit_code: 'B-203', surface: 'home:for_you', position: 0 }) // the same card again: skipped
    queue.add({ kind: 'click', unit_code: 'B-203', surface: 'home:for_you', position: 0 })
    show('queue.pending (the repeated impression skipped)', queue.pending)
    await queue.flush(true)
    show('flush(true) → what went to POST /me/events', sent)
  })
})
