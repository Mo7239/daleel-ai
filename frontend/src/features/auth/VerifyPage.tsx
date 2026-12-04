import { useState } from 'react'
import { Link, Navigate, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { OtpInput } from '@/components/ui/OtpInput'
import { isApiError } from '@/lib/api'
import { UNKNOWN_MESSAGE } from '@/lib/api/errors'

import { CodeHeader } from './CodeHeader'
import { codeStepOf, type CodeStep } from './flow'
import { ResendCode } from './ResendCode'

/** After signup. Opened without a signup behind it (direct link, browser refresh) → back to the form. */
export function VerifyPage() {
  const { state } = useLocation()
  const step = codeStepOf(state)
  return step ? <VerifyCode step={step} /> : <Navigate to="/register" replace />
}

function VerifyCode({ step }: { step: CodeStep }) {
  const { auth, signedIn } = useSession()
  const [sent, setSent] = useState(step.sent)
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const confirm = async (value: string) => {
    if (busy || value.length !== 6) return
    setBusy(true)
    setError(null)
    try {
      signedIn(await auth.verify({ contact: step.contact, code: value })) // GuestOnly takes it from here
    } catch (e) {
      setError(isApiError(e) ? e.message : UNKNOWN_MESSAGE)
      setCode('') // a fresh start for the next try
      setBusy(false)
    }
  }

  return (
    <div className="animate-rise">
      <CodeHeader title="اكتب الكود" to={sent.to} minutes={Math.round(sent.expires_in_s / 60)} />
      {error && <Alert className="mt-6">{error}</Alert>}
      <div className="mt-7.5">
        <OtpInput value={code} onChange={setCode} onComplete={confirm} error={error !== null} disabled={busy} autoFocus />
      </div>
      <div className="text-center">
        <ResendCode
          waitSeconds={sent.resend_after_s}
          send={(captcha) => auth.resend({ contact: step.contact }, captcha)}
          onSent={(next) => {
            setSent(next)
            setError(null)
          }}
        />
      </div>
      <Button className="mt-6.5" loading={busy} disabled={code.length !== 6} onClick={() => confirm(code)}>
        تأكيد
      </Button>
      <div className="mt-4.5 text-center">
        <Link to="/register" state={{ from: step.from }} className="text-sm text-bronze hover:text-cream">
          الإيميل غلط؟ غيّره
        </Link>
      </div>
    </div>
  )
}