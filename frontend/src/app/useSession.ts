// The session context and the hook pages use. The provider that fills it is SessionProvider.tsx
// (kept apart so React Fast Refresh can reload the provider without losing state).
import { createContext, use } from 'react'

import type { Customer, CustomerAuth, SignedIn } from '@/lib/api'

/** Output of useSession(). */
export type Session = {
  status: 'loading' | 'guest' | 'signed-in' // 'loading' only until the first /refresh answers
  customer: Customer | null
  expired: boolean // the last session ended by itself (not by "logout")
  auth: CustomerAuth // the auth endpoints, bound to this session's API client
  signedIn: (done: SignedIn) => void
  signOut: () => Promise<void>
  updated: (customer: Customer) => void // the account page changed the name / number / email: the header follows
}

export const SessionContext = createContext<Session | null>(null)

export function useSession(): Session {
  const session = use(SessionContext)
  if (!session) throw new Error('useSession() must be inside <SessionProvider>')
  return session
}
