import type { ReactNode } from 'react'
import { Navigate, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'

import { fromOf } from './flow'

/** The auth pages are for guests. Signed in (or just signed in on this page) → go where they were heading.
 *  This is also how every auth page "finishes": they call signedIn(...) and this sends them on. */
export function GuestOnly({ children }: { children: ReactNode }) {
  const { status } = useSession()
  const location = useLocation()
  if (status === 'loading') return null // a split second, until we know about the cookie (no flash of the form)
  if (status === 'signed-in') return <Navigate to={fromOf(location.state)} replace />
  return children
}