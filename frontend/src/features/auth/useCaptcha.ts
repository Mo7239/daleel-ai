// The Turnstile token of one form. A token works ONCE: after every attempt (right or wrong) we drop it and
// the widget fetches a new one. With captcha off (no site key) the form is always ready and sends no token.
import { useCallback, useRef, useState, type RefObject } from 'react'

import type { TurnstileHandle } from '@/components/ui/Turnstile'
import { captchaEnabled } from '@/lib/captcha'

/** Output of useCaptcha(): spread `widget` into <Turnstile {...captcha.widget} />. */
export type Captcha = {
  token: string | null
  ready: boolean // false while the widget has not passed yet → keep the submit button disabled
  afterAttempt: () => void
  widget: { ref: RefObject<TurnstileHandle | null>; onToken: (token: string | null) => void }
}

export function useCaptcha(enabled: boolean = captchaEnabled): Captcha {
  const ref = useRef<TurnstileHandle | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const afterAttempt = useCallback(() => ref.current?.reset(), [])
  return { token, ready: !enabled || token !== null, afterAttempt, widget: { ref, onToken: setToken } }
}