// The "مش عايز توصلك عروض؟" link in an offer email. Opening the page changes nothing (mail scanners open links):
// it says who it is for and asks; one press stops marketing messages on every channel. They can turn them back on
// from their account page.
import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError } from '@/lib/api'

type State = { first_name: string; subscribed: boolean }

export function UnsubscribePage() {
  const { token = '' } = useParams()
  const { auth } = useSession()
  const [state, setState] = useState<State | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const path = `/offers/unsubscribe/${encodeURIComponent(token)}`

  useEffect(() => {
    auth.client
      .get<State>(path)
      .then(setState)
      .catch((e: unknown) => setError(isApiError(e) ? e.message : 'الرابط ده مش شغال.'))
  }, [auth.client, path])

  const stop = async () => {
    setBusy(true)
    try {
      setState(await auth.client.post<State>(path))
      setDone(true)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نوقفها دلوقتي. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div>
      <h1 className="font-kufi text-[26px] font-bold">العروض</h1>
      {error && <Alert className="mt-5">{error}</Alert>}
      {!state && !error && <p className="mt-5 text-muted">لحظة…</p>}
      {state && (
        <div className="mt-5">
          {state.subscribed ? (
            <>
              <p className="leading-7 text-soft">أهلًا {state.first_name}، توقف العروض اللي بتوصلك من دليل؟ رسايل الحجز والمعاينات هتفضل توصلك عادي.</p>
              <Button className="mt-6" loading={busy} onClick={() => void stop()}>
                وقّف العروض
              </Button>
            </>
          ) : (
            <p role="status" className="leading-7 text-soft">
              {done ? `تمام يا ${state.first_name}، مش هتوصلك عروض تاني.` : `العروض واقفة أصلًا يا ${state.first_name}.`} تقدر ترجّعها من{' '}
              <Link to="/me/account" className="text-bronze hover:underline">
                حسابك
              </Link>{' '}
              في أي وقت.
            </p>
          )}
        </div>
      )}
    </div>
  )
}
