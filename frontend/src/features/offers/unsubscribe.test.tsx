// The stop-offers link from an offer email: opening it changes nothing; one press stops them.
import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { renderApp } from '@/test/renderApp'
import { API } from '@/test/server'

const TOKEN = '0123456789abcdef0123456789abcdef'

describe('وقّف العروض', () => {
  it('asks first, then stops them and points to the account page', async () => {
    let stopped = false
    const { user } = renderApp(`/unsubscribe/${TOKEN}`, {
      handlers: [
        http.get(`${API}/offers/unsubscribe/${TOKEN}`, () => HttpResponse.json({ first_name: 'سارة', subscribed: !stopped })),
        http.post(`${API}/offers/unsubscribe/${TOKEN}`, () => ((stopped = true), HttpResponse.json({ first_name: 'سارة', subscribed: false }))),
      ],
    })
    expect(await screen.findByText(/أهلًا سارة/)).toBeInTheDocument()
    expect(stopped).toBe(false)
    await user.click(screen.getByRole('button', { name: 'وقّف العروض' }))
    expect(await screen.findByRole('status')).toHaveTextContent('مش هتوصلك عروض تاني')
    expect(screen.getByRole('link', { name: 'حسابك' })).toHaveAttribute('href', '/me/account')
    expect(stopped).toBe(true)
  })
})
