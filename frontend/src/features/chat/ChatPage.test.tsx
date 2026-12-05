import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it, vi } from 'vitest'

import { CONV, listAnswers, message, reply, ROW, sendAnswers, sse } from '@/test/chat'
import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { card } from '@/test/units'

const SLOW = { timeout: 4000 } // the first markdown render of a test file is slow on a cold machine
const box = () => screen.getByRole('textbox', { name: 'رسالتك لدليل' })

describe('<ChatPage />', () => {
  it("a visitor can't open a saved conversation: sign in first, then back to it", async () => {
    const { router } = renderApp(`/chat/${CONV}`)
    await vi.waitFor(() => expect(router.state.location.pathname).toBe('/login'))
    expect(router.state.location.state).toEqual({ from: `/chat/${CONV}` })
  })

  it('welcome: a starter is sent at once; the reply, its cards and quick replies show; the address gets the id', async () => {
    const seen: unknown[] = []
    const { router, user } = renderApp('/chat', {
      as: SARA,
      handlers: [
        sendAnswers(
          [
            ['status', { key: 'search_units', text: 'بدوّرلك على وحدات تناسبك…' }],
            ['reply', reply({ cards: [card()], suggestions: ['وريني خطط السداد'] })],
          ],
          seen,
        ),
      ],
    })
    expect(await screen.findByRole('heading', { name: 'أهلًا يا سارة، أنا دليل' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'كلّم دليل (مش متاح دلوقتي)' })).toBeDisabled() // the voice didn't answer
    expect(screen.getByRole('button', { name: 'صورة (قريبًا)' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'عايز شقة 3 أوض في حدود 5 مليون' }))
    expect(await screen.findByText('وحدتين', {}, SLOW)).toBeInTheDocument() // markdown bold
    expect(seen).toEqual([{ conversation_id: null, text: 'عايز شقة 3 أوض في حدود 5 مليون' }])
    const cards = await screen.findByLabelText('الوحدات المقترحة')
    expect(within(cards).getByRole('link', { name: /A-019/ })).toHaveAttribute('href', '/units/A-019')
    await vi.waitFor(() => expect(router.state.location.pathname).toBe(`/chat/${CONV}`))
    expect(screen.queryByRole('heading', { name: /أهلًا/ })).not.toBeInTheDocument()

    // the next message goes to the same conversation; tapping a quick reply sends it
    await user.click(within(await screen.findByLabelText('ردود سريعة')).getByRole('button', { name: 'وريني خطط السداد' }))
    await vi.waitFor(() => expect(seen).toHaveLength(2))
    expect(seen[1]).toEqual({ conversation_id: CONV, text: 'وريني خطط السداد' })
  })

  it('Enter sends, Shift+Enter is a new line; the confirm buttons send plain words', async () => {
    const seen: unknown[] = []
    const { user } = renderApp('/chat', {
      as: SARA,
      handlers: [sendAnswers([['reply', reply({ text: 'أأكد المعاينة يوم السبت 11 الصبح؟', awaiting_confirmation: true })]], seen)],
    })
    await user.type(await screen.findByRole('textbox', { name: 'رسالتك لدليل' }), 'احجزلي{Shift>}{Enter}{/Shift}السبت')
    expect(box()).toHaveValue('احجزلي\nالسبت')
    await user.keyboard('{Enter}')
    expect(await screen.findByText('أأكد المعاينة يوم السبت 11 الصبح؟', {}, SLOW)).toBeInTheDocument()
    expect(box()).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'أيوه أكد' }))
    await vi.waitFor(() => expect(seen).toHaveLength(2))
    expect(seen[1]).toMatchObject({ text: 'أيوه أكد' })
  })

  it('an earlier conversation: its history and the list with it marked', async () => {
    renderApp(`/chat/${CONV}`, {
      as: SARA,
      handlers: [
        listAnswers([ROW]),
        http.get(`${API}/chat/conversations/:id/messages`, () =>
          HttpResponse.json({ conversation_id: CONV, has_more: false, messages: [message(1, 'customer', 'عندكم دوبلكس؟'), message(2, 'assistant', 'أيوه عندنا.')] }),
        ),
      ],
    })
    expect(await screen.findByText('عندكم دوبلكس؟')).toBeInTheDocument()
    expect(screen.getByText('أيوه عندنا.')).toBeInTheDocument()
    const list = (await screen.findAllByRole('navigation', { name: 'المحادثات' }))[0]!
    expect(await within(list).findByRole('link', { name: /شقة 3 أوض/ })).toHaveAttribute('aria-current', 'page')
  })

  it('the list of conversations failing (the chat is down) says so, never "no conversations yet"', async () => {
    let down = true
    const { user } = renderApp('/chat', {
      as: SARA,
      handlers: [http.get(`${API}/chat/conversations`, () => (down ? apiError(503, 'chat_unavailable', 'الشات مش متاح دلوقتي.') : HttpResponse.json({ conversations: [ROW] })))],
    })
    const list = (await screen.findAllByRole('navigation', { name: 'المحادثات' }))[0]!
    expect(await within(list).findByRole('alert')).toHaveTextContent('مقدرناش نجيب محادثاتك دلوقتي، هي محفوظة.')
    expect(within(list).queryByText('لسه مفيش محادثات.')).not.toBeInTheDocument()
    down = false
    await user.click(within(list).getByRole('button', { name: 'حاول تاني' }))
    expect(await within(list).findByText(ROW.title)).toBeInTheDocument()
  })

  it('a conversation that is not theirs or not there', async () => {
    renderApp('/chat/nope', {
      as: SARA,
      handlers: [http.get(`${API}/chat/conversations/:id/messages`, () => apiError(404, 'not_found', 'مش موجودة'))],
    })
    expect(await screen.findByRole('heading', { name: 'المحادثة دي مش موجودة' })).toBeInTheDocument()
  })

  it('refused before the turn: the bubble says why, "ابعت تاني" resends; too many messages locks the box with a countdown', async () => {
    let calls = 0
    const { user } = renderApp('/chat', {
      as: SARA,
      handlers: [
        http.post(`${API}/chat/messages`, () => {
          calls += 1
          return calls === 1
            ? apiError(503, 'chat_unavailable', 'الشات مش متاح دلوقتي، جرّب كمان شوية.')
            : apiError(429, 'rate_limited', 'بعت رسايل كتير.', { retry_after_s: 30 })
        }),
      ],
    })
    await user.type(await screen.findByRole('textbox', { name: 'رسالتك لدليل' }), 'مرحبا{Enter}')
    expect(await screen.findByText(/مبعتتش: الشات مش متاح دلوقتي/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'ابعت تاني' }))
    expect(await screen.findByText(/تقدر تبعت تاني بعد 30 ثانية/)).toBeInTheDocument()
    expect(screen.getAllByText('مرحبا')).toHaveLength(1) // the retried bubble replaced the first one
    await user.type(box(), 'تاني')
    expect(screen.getByRole('button', { name: 'ابعت' })).toBeDisabled()
  })

  it('broke midway: an Arabic line and "حاول تاني"', async () => {
    const seen: unknown[] = []
    const { user } = renderApp('/chat', {
      as: SARA,
      handlers: [sendAnswers([['error', { code: 'turn_failed', message_ar: 'حصلت مشكلة وأنا بجهز الرد.' }]], seen)],
    })
    await user.type(await screen.findByRole('textbox', { name: 'رسالتك لدليل' }), 'سؤال{Enter}')
    expect(await screen.findByText('حصلت مشكلة وأنا بجهز الرد.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'حاول تاني' }))
    await vi.waitFor(() => expect(seen).toHaveLength(2))
  })

  it('from a unit page: the chip and the question already started', async () => {
    renderApp('/chat?unit=A-019', { as: SARA })
    expect(await screen.findByText('عن الوحدة')).toBeInTheDocument()
    expect(box()).toHaveValue('عندي سؤال عن الوحدة A-019: ')
  })

  it('the counter shows near the limit and too long cannot be sent', async () => {
    const { user } = renderApp('/chat', { as: SARA })
    await user.click(await screen.findByRole('textbox', { name: 'رسالتك لدليل' }))
    await user.paste('ا'.repeat(2001))
    expect(screen.getByText('2001/2000')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'ابعت' })).toBeDisabled()
  })

  it('a visitor: one real answer with its cards, no quick replies, then "اعمل حساب" that comes back to claim it', async () => {
    const seen: unknown[] = []
    const auth: (string | null)[] = []
    const { user } = renderApp('/chat', {
      handlers: [
        http.post(`${API}/chat/guest/messages`, async ({ request }) => {
          seen.push(await request.json())
          auth.push(request.headers.get('Authorization'))
          return sse([['reply', reply({ cards: [card()], suggestions: ['وريني خطط السداد'] })]])
        }),
      ],
    })
    expect(await screen.findByRole('heading', { name: 'أهلًا، أنا دليل' })).toBeInTheDocument()
    expect(screen.getByText('تقدر تسأل سؤال واحد من غير حساب، وبعدها تعمل حساب مجاني وتكمّل')).toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'المحادثات' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'إيه خطط السداد المتاحة؟' }))
    expect(await screen.findByText('وحدتين', {}, SLOW)).toBeInTheDocument()
    expect(seen).toEqual([{ text: 'إيه خطط السداد المتاحة؟' }])
    expect(auth).toEqual([null]) // a visitor has no token: the API knows them by its cookie
    expect(within(await screen.findByLabelText('الوحدات المقترحة')).getByRole('link', { name: /A-019/ })).toBeInTheDocument()
    expect(screen.queryByLabelText('ردود سريعة')).not.toBeInTheDocument()

    const card_ = await screen.findByRole('region', { name: 'كمّل مع دليل' })
    expect(within(card_).getByRole('link', { name: 'اعمل حساب' })).toHaveAttribute('href', '/register')
    expect(screen.queryByRole('textbox', { name: 'رسالتك لدليل' })).not.toBeInTheDocument()
    expect(sessionStorage.getItem('daleel.guestChat')).toBe('1') // claimed after signing in, wherever they go
  })

  it('a visitor who comes back sees their message, and a second message asks them to sign up', async () => {
    renderApp('/chat', {
      handlers: [
        http.get(`${API}/chat/guest`, () =>
          HttpResponse.json({ conversation_id: CONV, has_more: false, messages: [message(1, 'customer', 'عندكم دوبلكس؟'), message(2, 'assistant', 'أيوه عندنا.')] }),
        ),
      ],
    })
    expect(await screen.findByText('أيوه عندنا.')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'كمّل مع دليل' })).toBeInTheDocument()
  })

  it('a visitor whose message was already used (another tab) is asked to sign up', async () => {
    const { user } = renderApp('/chat', {
      handlers: [http.post(`${API}/chat/guest/messages`, () => apiError(403, 'sign_up_required', 'علشان تكمّل مع دليل اعمل حساب مجاني.'))],
    })
    await user.type(await screen.findByRole('textbox', { name: 'رسالتك لدليل' }), 'سؤال تاني{Enter}')
    expect(await screen.findByText(/مبعتتش: علشان تكمّل مع دليل/)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'كمّل مع دليل' })).toBeInTheDocument()
  })

  it('signed in after asking as a visitor: the conversation moves to the account and opens', async () => {
    let claims = 0
    const { router } = renderApp('/chat?claim=1', {
      as: SARA,
      handlers: [
        http.post(`${API}/chat/claim`, () => {
          claims += 1
          return HttpResponse.json({ conversation_id: CONV })
        }),
        http.get(`${API}/chat/conversations/:id/messages`, () =>
          HttpResponse.json({ conversation_id: CONV, has_more: false, messages: [message(1, 'customer', 'عندكم دوبلكس؟'), message(2, 'assistant', 'أيوه عندنا.')] }),
        ),
      ],
    })
    await vi.waitFor(() => expect(router.state.location.pathname).toBe(`/chat/${CONV}`))
    expect(await screen.findByText('أيوه عندنا.')).toBeInTheDocument()
    expect(claims).toBe(1)
  })

  it('voice: "كلّم دليل" opens the voice screen over the chat, X brings the chat back', async () => {
    const { user } = renderApp('/chat', {
      as: SARA,
      handlers: [http.get(`${API}/chat/voice`, () => HttpResponse.json({ listen: true, speak: true, max_seconds: 60 }))],
    })
    await user.click(await screen.findByRole('button', { name: 'كلّم دليل' }))
    expect(await screen.findByRole('dialog', { name: 'كلّم دليل' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'دوس مطوّل واتكلم' })).toBeEnabled()
    await user.click(screen.getByRole('button', { name: 'اقفل وارجع للشات' }))
    expect(screen.queryByRole('dialog', { name: 'كلّم دليل' })).not.toBeInTheDocument()
    expect(box()).toBeInTheDocument()
  })

  it('voice in the history: the spoken message says "صوت", the spoken reply can be heard again', async () => {
    renderApp(`/chat/${CONV}`, {
      as: SARA,
      handlers: [
        listAnswers([ROW]),
        http.get(`${API}/chat/voice`, () => HttpResponse.json({ listen: true, speak: true, max_seconds: 60 })),
        http.get(`${API}/chat/conversations/:id/messages`, () =>
          HttpResponse.json({
            conversation_id: CONV,
            has_more: false,
            messages: [
              message(1, 'customer', 'عاوز شقة تلات أوض', { voice: true }),
              message(2, 'assistant', 'عندي ليك شقة في عمارة B.', { spoken: true }),
              message(3, 'customer', 'وفي الدور التالت؟'),
              message(4, 'assistant', 'أيوه فيه.'),
            ],
          }),
        ),
      ],
    })
    expect(await screen.findByText('عاوز شقة تلات أوض')).toBeInTheDocument()
    expect(screen.getAllByText('صوت')).toHaveLength(1)
    expect(screen.getAllByRole('button', { name: 'اسمعه تاني' })).toHaveLength(1)
  })

  it('a visitor has no voice: the microphone is "قريبًا"', async () => {
    renderApp('/chat')
    expect(await screen.findByRole('button', { name: 'رسالة صوتية (قريبًا)' })).toBeDisabled()
    expect(screen.queryByRole('button', { name: /كلّم دليل/ })).not.toBeInTheDocument()
  })
})
