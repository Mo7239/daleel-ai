import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { HomeFeed, RecommendedCard } from '@/lib/api'
import { apiError, renderApp, SARA } from '@/test/renderApp'
import { API } from '@/test/server'
import { B104, card } from '@/test/units'

const rec = (c = card(), reason = 'شقة 3 غرف في حدود ميزانيتك'): RecommendedCard => ({ card: c, reason_ar: reason, reasons_ar: [reason], score: 88 })

/** An answer for the rows that also records whether the request carried the customer's token. */
function feed(body: HomeFeed) {
  const tokens: (string | null)[] = []
  return {
    tokens,
    handlers: [
      http.get(`${API}/recommendations/home`, ({ request }) => {
        tokens.push(request.headers.get('Authorization'))
        return HttpResponse.json(body)
      }),
    ],
  }
}

const VISITOR: HomeFeed = {
  personalized: false,
  rows: [
    { key: 'popular', title_ar: 'الأكتر مشاهدة الأسبوع ده', cards: [rec(card(), 'من الأكتر مشاهدة الأسبوع ده'), rec(B104, 'من الأكتر مشاهدة الأسبوع ده')] },
    { key: 'ready', title_ar: 'جاهزة للاستلام', cards: [rec(card(), 'جاهزة للاستلام'), rec(B104, 'جاهزة للاستلام')] },
  ],
}

describe('<HomePage />', () => {
  it('a visitor: the shared rows, each card with its reason, and why an account is worth it', async () => {
    const { tokens, handlers } = feed(VISITOR)
    renderApp('/', { handlers })
    expect(screen.getByRole('heading', { level: 1, name: 'لاقي بيتك الجاي من غير لف' })).toBeInTheDocument()
    const facts = await screen.findByLabelText('المشروع في أرقام') // counted by the API, never typed by hand
    expect(facts).toHaveTextContent('100وحدة متاحة دلوقتي')
    expect(screen.getByRole('heading', { level: 2, name: 'من أول ما تدوّر لحد ما تعاين' })).toBeInTheDocument()
    const popular = await screen.findByRole('list', { name: 'الأكتر مشاهدة الأسبوع ده' })
    expect(within(popular).getAllByRole('link', { name: /كود/ })).toHaveLength(2)
    expect(within(popular).getAllByText('من الأكتر مشاهدة الأسبوع ده')).toHaveLength(2)
    expect(screen.getByRole('heading', { level: 2, name: 'جاهزة للاستلام' })).toBeInTheDocument()
    expect(screen.getByText('خلّي دليل يختارلك')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'اعمل حساب مجاني' })).toHaveAttribute('href', '/register')
    expect(screen.getByRole('link', { name: 'شوف الكل' })).toHaveAttribute('href', '/units?ready=1')
    expect(tokens).toEqual([null]) // no session: asked without a token (and no failed sign-in on the way)
  })

  it("a customer: greeted by name, their rows (asked with their token), the full list in the same order", async () => {
    const { tokens, handlers } = feed({
      personalized: true,
      rows: [
        { key: 'for_you', title_ar: 'مختارة ليك', cards: [rec(), rec(B104, 'أقل من ميزانيتك بـ 1.5 مليون')] },
        { key: 'similar', title_ar: 'شبه اللي عجبك', cards: [rec(B104, 'شبه A-019 اللي حفظتها'), rec(card({ code: 'C-301', url: '/units/C-301' }), 'شبه A-019 اللي حفظتها')] },
      ],
    })
    renderApp('/', { as: SARA, handlers })
    expect(await screen.findByRole('heading', { level: 1, name: 'أهلًا يا سارة، دي وحدات على ذوقك' })).toBeInTheDocument()
    const mine = await screen.findByRole('list', { name: 'مختارة ليك' })
    expect(within(mine).getByText('أقل من ميزانيتك بـ 1.5 مليون')).toBeInTheDocument()
    expect(within(mine).getByRole('link', { name: /كود A-019/ })).toHaveAttribute('href', '/units/A-019')
    expect(screen.getByRole('link', { name: 'كل الوحدات بالترتيب ده' })).toHaveAttribute('href', '/units?sort=for_you')
    expect(screen.getAllByText('شبه A-019 اللي حفظتها')).toHaveLength(2)
    expect(screen.queryByText('خلّي دليل يختارلك')).not.toBeInTheDocument()
    expect(screen.queryByText('عاوز ترشيحات أدق؟')).not.toBeInTheDocument() // we know enough about her
    expect(tokens).toEqual(['Bearer tok-sara'])
  })

  it('a customer we know little about is asked to tell Daleel; a failure can be retried', async () => {
    let calls = 0
    const handlers = [
      http.get(`${API}/recommendations/home`, () =>
        ++calls === 1
          ? apiError(503, 'unavailable', 'الخدمة مش متاحة دلوقتي.')
          : HttpResponse.json({ personalized: true, rows: [{ key: 'for_you', title_ar: 'مختارة ليك', cards: [rec(), rec(B104)] }] }),
      ),
    ]
    const { user } = renderApp('/', { as: SARA, handlers })
    expect(await screen.findByText('الخدمة مش متاحة دلوقتي.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'حاول تاني' }))
    expect(await screen.findByText('عاوز ترشيحات أدق؟')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'ابدأ مع دليل' })).toHaveAttribute('href', '/chat')
  })
})
