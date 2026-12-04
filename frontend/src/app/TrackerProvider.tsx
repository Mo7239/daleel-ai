// One event queue for the customer site (lib/tracking/queue.ts), bound to the session: it records only while a
// customer is signed in, starts a new page visit when the path changes, and sends what is waiting when the tab is
// hidden or closed. Everything is in our own API (POST /me/events): no third-party tracker on the site.
import { useEffect, useMemo, type ReactNode } from 'react'
import { useLocation } from 'react-router'

import { recommendationsApi } from '@/lib/api'
import { EventQueue } from '@/lib/tracking/queue'

import { useSession } from './useSession'
import { TrackerContext, type Tracker } from './useTracker'

export function TrackerProvider({ children }: { children: ReactNode }) {
  const { status, auth } = useSession()
  const queue = useMemo(() => {
    const api = recommendationsApi(auth.client)
    return new EventQueue((events, keepalive) => api.events(events, keepalive))
  }, [auth.client])
  const { pathname } = useLocation()

  useEffect(() => {
    queue.setEnabled(status === 'signed-in')
  }, [queue, status])

  useEffect(() => {
    queue.newPage()
  }, [queue, pathname])

  useEffect(() => {
    const leave = () => void queue.flush(true)
    const hidden = () => document.visibilityState === 'hidden' && leave()
    window.addEventListener('pagehide', leave)
    document.addEventListener('visibilitychange', hidden)
    return () => {
      window.removeEventListener('pagehide', leave)
      document.removeEventListener('visibilitychange', hidden)
      void queue.flush()
    }
  }, [queue])

  const tracker = useMemo<Tracker>(
    () => ({ track: (event) => queue.add(event), flush: (keepalive = false) => void queue.flush(keepalive) }),
    [queue],
  )
  return <TrackerContext value={tracker}>{children}</TrackerContext>
}
