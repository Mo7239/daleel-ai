// Cloudflare's script never loads in tests: a fake window.turnstile stands in and lets us press its buttons.
import { act, render, screen } from '@testing-library/react'
import { createRef } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { TurnstileOptions } from '@/lib/captcha'

import { Turnstile, type TurnstileHandle } from './Turnstile'

function fakeTurnstile() {
  let options: TurnstileOptions | undefined
  const api = {
    render: vi.fn((_: HTMLElement, o: TurnstileOptions) => {
      options = o
      return 'widget-1'
    }),
    reset: vi.fn(),
    remove: vi.fn(),
  }
  window.turnstile = api
  return { api, pass: (token: string) => options?.callback(token), expire: () => options?.['expired-callback']?.(), options: () => options }
}

afterEach(() => {
  delete window.turnstile
})

describe('<Turnstile />', () => {
  it('renders the widget in Arabic, dark, and hands over each token', async () => {
    const cf = fakeTurnstile()
    const onToken = vi.fn()
    render(<Turnstile siteKey="1x00000000000000000000AA" onToken={onToken} />)
    await vi.waitFor(() => expect(cf.api.render).toHaveBeenCalledOnce())
    expect(cf.options()).toMatchObject({ sitekey: '1x00000000000000000000AA', theme: 'dark', language: 'ar' })

    act(() => cf.pass('XXXX.DUMMY.TOKEN.XXXX'))
    expect(onToken).toHaveBeenLastCalledWith('XXXX.DUMMY.TOKEN.XXXX')
    act(() => cf.expire())
    expect(onToken).toHaveBeenLastCalledWith(null)
  })

  it('reset() drops the used token and asks Cloudflare for a new one', async () => {
    const cf = fakeTurnstile()
    const onToken = vi.fn()
    const ref = createRef<TurnstileHandle>()
    render(<Turnstile siteKey="1x00000000000000000000AA" onToken={onToken} ref={ref} />)
    await vi.waitFor(() => expect(cf.api.render).toHaveBeenCalled())
    act(() => ref.current?.reset())
    expect(onToken).toHaveBeenLastCalledWith(null)
    expect(cf.api.reset).toHaveBeenCalledWith('widget-1')
  })

  it('removes the widget when the page closes', async () => {
    const cf = fakeTurnstile()
    const { unmount } = render(<Turnstile siteKey="1x00000000000000000000AA" onToken={vi.fn()} />)
    await vi.waitFor(() => expect(cf.api.render).toHaveBeenCalled())
    unmount()
    expect(cf.api.remove).toHaveBeenCalledWith('widget-1')
  })

  it('no site key (local work) → nothing at all', () => {
    const { container } = render(<Turnstile siteKey="" onToken={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})