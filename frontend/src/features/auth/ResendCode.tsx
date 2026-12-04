import { useState } from 'react'

import { Turnstile } from '@/components/ui/Turnstile'
import { isApiError, type CodeSent } from '@/lib/api'

import { clock, useCountdown } from './useCountdown'
import { useCaptcha } from './useCaptcha'

/** Input of <ResendCode>.
 *  waitSeconds — the API's resend_after_s for the code already sent
 *  send        — asks the API for a new code (with the captcha token: resend is bot-protected too)
 *  onSent      — the new CodeSent (the page updates the masked address / validity) */
type ResendCodeProps = {
  waitSeconds: number
  send: (captcha: string | null) => Promise<CodeSent>
  onSent: (sent: CodeSent) => void
}

/** "تقدر تطلب كود تاني بعد 0:42" → then the button. A 429 from the API restarts the clock with ITS wait. */
export function ResendCode({ waitSeconds, send, onSent }: ResendCodeProps) {
  const countdown = useCountdown(waitSeconds)
  const captcha = useCaptcha()
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null)

  const resend = async () => {
    setBusy(true)
    setNote(null)
    try {
      const sent = await send(captcha.token)
      onSent(sent)
      countdown.restart(sent.resend_after_s)
      setNote({ tone: 'ok', text: 'بعتنالك كود جديد. الكود القديم مبقاش شغال.' })
    } catch (error) {
      if (isApiError(error) && error.retryAfterS) countdown.restart(error.retryAfterS)
      setNote({ tone: 'error', text: isApiError(error) ? error.message : 'حصلت مشكلة، جرّب تاني.' })
    } finally {
      setBusy(false)
      captcha.afterAttempt()
    }
  }

  return (
    <div className="mt-5.5 text-sm">
      {countdown.secondsLeft > 0 ? (
        <p className="text-faint">
          تقدر تطلب كود تاني بعد <b className="tabular text-cream">{clock(countdown.secondsLeft)}</b>
        </p>
      ) : (
        <div className="flex flex-col items-center gap-3">
          <Turnstile {...captcha.widget} />
          <button
            type="button"
            onClick={resend}
            disabled={busy || !captcha.ready}
            className="cursor-pointer font-semibold text-bronze hover:text-cream disabled:cursor-not-allowed disabled:opacity-55"
          >
            {busy ? 'بنبعت…' : 'ابعتلي كود جديد'}
          </button>
        </div>
      )}
      {note && (
        <p role={note.tone === 'error' ? 'alert' : 'status'} className={note.tone === 'error' ? 'mt-2 text-late-text' : 'mt-2 text-ok-text'}>
          {note.text}
        </p>
      )}
    </div>
  )
}