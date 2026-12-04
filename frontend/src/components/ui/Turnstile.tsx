import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react'

import { loadTurnstile, turnstileSiteKey, type TurnstileApi } from '@/lib/captcha'

/** What a page can do with the widget (through `ref`): get a fresh token after every submit. */
export type TurnstileHandle = { reset: () => void }

/** Input of <Turnstile>.
 *  onToken — the token when the check passes; null when it expires, fails, or is reset
 *  siteKey — for tests; the app uses VITE_TURNSTILE_SITE_KEY */
type TurnstileProps = {
  onToken: (token: string | null) => void
  siteKey?: string
  ref?: Ref<TurnstileHandle>
}

/** The bot check under a form. A token works ONCE, so the page calls ref.reset() after each attempt.
 *  With no site key (local work) it renders nothing — `captchaEnabled` tells the page not to wait for it. */
export function Turnstile({ onToken, siteKey = turnstileSiteKey, ref }: TurnstileProps) {
  const box = useRef<HTMLDivElement>(null)
  const widget = useRef<{ api: TurnstileApi; id: string } | null>(null)
  const [failed, setFailed] = useState(false)
  const onTokenRef = useRef(onToken)
  useEffect(() => {
    onTokenRef.current = onToken // the latest callback, without re-creating the widget on every render
  }, [onToken])

  useImperativeHandle(ref, () => ({
    reset: () => {
      onTokenRef.current(null)
      if (widget.current) widget.current.api.reset(widget.current.id)
    },
  }))

  useEffect(() => {
    if (!siteKey) return
    let cancelled = false
    loadTurnstile()
      .then((api) => {
        if (cancelled || !box.current) return
        const id = api.render(box.current, {
          sitekey: siteKey,
          theme: 'dark',
          language: 'ar',
          size: 'flexible',
          callback: (token) => onTokenRef.current(token),
          'expired-callback': () => onTokenRef.current(null),
          'error-callback': () => onTokenRef.current(null),
        })
        widget.current = { api, id }
      })
      .catch(() => {
        if (!cancelled) setFailed(true)
      })
    return () => {
      cancelled = true
      if (widget.current) widget.current.api.remove(widget.current.id)
      widget.current = null
    }
  }, [siteKey])

  if (!siteKey) return null
  return (
    <div>
      <div ref={box} className="min-h-[65px]" />
      {failed && (
        <p role="alert" className="mt-2 text-[13px] text-late-text">
          مقدرناش نحمّل التحقق. اتأكد من النت واعمل تحديث للصفحة.
        </p>
      )}
    </div>
  )
}