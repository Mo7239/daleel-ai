// The team dashboard's session, for every page. On start it asks /staff/auth/refresh once (the staff cookie goes by
// itself): a live session → /staff/me; none → the sign-in page. A temporary password (a new account, or a new
// password from the admin) keeps the session on "choose your password" until it is changed.
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { staff as defaultAuth, type StaffAuth, type StaffMe, type StaffSignedIn } from '@/lib/api'

import { StaffSessionContext, type StaffSession } from './useStaffSession'

/** Input: `auth` only for tests (a fresh client per test); the dashboard uses the shared one. */
export function StaffSessionProvider({ auth = defaultAuth, children }: { auth?: StaffAuth; children: ReactNode }) {
  const [status, setStatus] = useState<StaffSession['status']>('loading')
  const [me, setMe] = useState<StaffMe | null>(null)
  const [expired, setExpired] = useState(false)
  const [temporary, setTemporary] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    auth
      .restore()
      .then(async (alive) => {
        const who = alive ? await auth.me() : null
        if (cancelled) return
        setMe(who)
        setStatus(who ? 'signed-in' : 'signed-out')
      })
      .catch(() => !cancelled && setStatus('signed-out'))
    const stop = auth.onSession((event) => {
      if (event === 'expired') {
        setMe(null)
        setStatus('signed-out')
        setExpired(true)
      }
    })
    return () => {
      cancelled = true
      stop()
    }
  }, [auth])

  const signedIn = useCallback(
    async (done: StaffSignedIn, password: string) => {
      setTemporary(done.must_change_password ? password : null)
      setMe(await auth.me())
      setStatus('signed-in')
      setExpired(false)
    },
    [auth],
  )

  const passwordChanged = useCallback(async () => {
    setTemporary(null)
    setMe(await auth.me())
  }, [auth])

  const signOut = useCallback(async () => {
    try {
      await auth.logout()
    } finally {
      setMe(null)
      setTemporary(null)
      setStatus('signed-out')
    }
  }, [auth])

  const value = useMemo<StaffSession>(
    () => ({ status, me, expired, auth, temporary, signedIn, passwordChanged, signOut }),
    [status, me, expired, auth, temporary, signedIn, passwordChanged, signOut],
  )
  return <StaffSessionContext value={value}>{children}</StaffSessionContext>
}
