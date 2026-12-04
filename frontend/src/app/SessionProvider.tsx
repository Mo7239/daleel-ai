// Who is signed in on the customer site, for every page. One provider at the top of the app:
//
//   on start   asks /refresh once (the cookie goes by itself): a live session → loads /me; none → guest
//   sign in    pages hand over what login/verify/reset returned (the token is already in the client)
//   expired    the client says the session died on its own → back to guest, and `expired` lets the
//              login page say "انتهت جلستك" instead of a silent bounce
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { customer as defaultAuth, type Customer, type CustomerAuth, type SignedIn } from '@/lib/api'

import { SessionContext, type Session } from './useSession'

/** Input: `auth` only for tests (a fresh client per test); the app uses the shared one. */
export function SessionProvider({ auth = defaultAuth, children }: { auth?: CustomerAuth; children: ReactNode }) {
  const [status, setStatus] = useState<Session['status']>('loading')
  const [customer, setCustomer] = useState<Customer | null>(null)
  const [expired, setExpired] = useState(false)

  useEffect(() => {
    let cancelled = false
    auth
      .restore()
      .then(async (alive) => {
        const me = alive ? await auth.me() : null
        if (cancelled) return
        setCustomer(me)
        setStatus(me ? 'signed-in' : 'guest')
      })
      .catch(() => {
        if (!cancelled) setStatus('guest') // API unreachable: browse as a guest, the next request will tell
      })
    const stop = auth.onSession((event) => {
      if (event === 'expired') {
        setCustomer(null)
        setStatus('guest')
        setExpired(true)
      }
    })
    return () => {
      cancelled = true
      stop()
    }
  }, [auth])

  const signedIn = useCallback((done: SignedIn) => {
    setCustomer(done.customer)
    setStatus('signed-in')
    setExpired(false)
  }, [])

  const signOut = useCallback(async () => {
    try {
      await auth.logout()
    } finally {
      setCustomer(null)
      setStatus('guest')
    }
  }, [auth])

  const updated = useCallback((next: Customer) => setCustomer(next), [])

  const value = useMemo<Session>(
    () => ({ status, customer, expired, auth, signedIn, signOut, updated }),
    [status, customer, expired, auth, signedIn, signOut, updated],
  )
  return <SessionContext value={value}>{children}</SessionContext>
}
