import { screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import { renderApp, SARA } from '@/test/renderApp'
import { API, server } from '@/test/server'

describe('<AppShell /> (the header of every customer page)', () => {
  it('a guest sees the sections and the way in', async () => {
    renderApp('/units')
    expect(screen.getByRole('link', { name: 'دليل، الصفحة الرئيسية' })).toHaveAttribute('href', '/')
    expect(screen.getByRole('link', { name: 'الوحدات' })).toHaveAttribute('aria-current', 'page')
    expect(await screen.findByRole('link', { name: 'حساب جديد' })).toHaveAttribute('href', '/register')
    expect(screen.getByRole('link', { name: 'دخول' })).toHaveAttribute('href', '/login')
  })

  it('a returning customer is greeted, and "خروج" signs them out', async () => {
    let loggedOut = false
    server.use(
      http.post(`${API}/auth/logout`, () => {
        loggedOut = true
        return new HttpResponse(null, { status: 204 })
      }),
    )
    const { user } = renderApp('/units', { as: SARA })
    expect(await screen.findByText('أهلًا يا سارة')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'حسابك يا سارة' })) // the menu: حجوزاتي, المفضلة, طلباتي, خروج
    expect(screen.getByRole('link', { name: 'حجوزاتي' })).toHaveAttribute('href', '/me/viewings')
    await user.click(screen.getByRole('button', { name: 'خروج' }))
    expect(await screen.findByRole('link', { name: 'دخول' })).toBeInTheDocument()
    expect(loggedOut).toBe(true)
  })
})
