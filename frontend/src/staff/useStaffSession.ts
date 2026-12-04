// Who is signed in on the team dashboard. The provider is StaffSessionProvider.tsx; pages read it with this hook.
import { createContext, use } from 'react'

import type { StaffAuth, StaffMe, StaffSignedIn } from '@/lib/api'

/** Output of useStaffSession(). */
export type StaffSession = {
  status: 'loading' | 'signed-out' | 'signed-in'
  me: StaffMe | null
  expired: boolean // the session died on its own: the sign-in page says so
  auth: StaffAuth
  /** The password typed at sign-in, kept in memory only until the first-password screen uses it (never stored). */
  temporary: string | null
  signedIn: (done: StaffSignedIn, password: string) => Promise<void>
  passwordChanged: () => Promise<void>
  signOut: () => Promise<void>
}

export const StaffSessionContext = createContext<StaffSession | null>(null)

export function useStaffSession(): StaffSession {
  const session = use(StaffSessionContext)
  if (!session) throw new Error('useStaffSession() outside <StaffSessionProvider>')
  return session
}
