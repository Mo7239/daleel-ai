// The auth endpoints as plain functions. Pages call these — never fetch, never the paths directly.
// Whatever signs someone in hands the token to the client; logout forgets it even if the API can't be reached.

import type { ApiClient, SessionEvent } from './client'
import type {
  CodeInput,
  CodeSent,
  ContactInput,
  Customer,
  Device,
  LoginInput,
  PasswordChangeInput,
  RegisterInput,
  ResetInput,
  SignedIn,
  StaffLoginInput,
  StaffMe,
  StaffSignedIn,
} from './types'

/** Customer site (/api/v1/auth/*, /api/v1/me/*). `captcha` = the Turnstile token for that one request. */
export function customerAuth(api: ApiClient) {
  const signIn = async (path: string, body: unknown, captcha?: string | null): Promise<SignedIn> => {
    const done = await api.post<SignedIn>(path, body, { captcha })
    api.setSession(done)
    return done
  }
  return {
    register: (input: RegisterInput, captcha: string | null) =>
      api.post<CodeSent>('/auth/register', input, { captcha }),
    verify: (input: CodeInput) => signIn('/auth/verify', input),
    resend: (input: ContactInput, captcha: string | null) =>
      api.post<CodeSent>('/auth/otp/resend', input, { captcha }),
    login: (input: LoginInput, captcha: string | null) => signIn('/auth/login', input, captcha),
    forgot: (identifier: string, captcha: string | null) =>
      api.post<CodeSent>('/auth/password/forgot', { identifier }, { captcha }),
    reset: (input: ResetInput) => signIn('/auth/password/reset', input),
    logout: async () => {
      try {
        await api.post<void>('/auth/logout')
      } finally {
        api.clear() // signed out on this page even if the API was unreachable
      }
    },
    /** On app start: is there a live session behind the cookie? (false = guest) */
    restore: () => api.refresh(),
    /** 'signed-in' / 'signed-out' / 'expired' — returns the unsubscribe function. */
    onSession: (listener: (event: SessionEvent) => void) => api.subscribe(listener),
    me: () => api.get<Customer>('/me', { auth: true }),
    devices: () => api.get<Device[]>('/me/sessions', { auth: true }),
    logoutOthers: () => api.post<{ ended: number }>('/me/sessions/logout-others', undefined, { auth: true }),
    /** A new email: a code goes to it; confirming it makes it the account's email (the old one until then). */
    startEmail: (email: string) =>
      api.post<CodeSent>('/me/contacts/verify-start', { kind: 'email', contact: email }, { auth: true }),
    confirmEmail: (email: string, code: string) =>
      api.post<Customer>('/me/contacts/verify-confirm', { kind: 'email', contact: email, code }, { auth: true }),
    /** The client behind this session: other endpoint groups (units ...) use it, so they share its token. */
    client: api,
  }
}

/** Staff dashboards (/api/v1/staff/*). */
export function staffAuth(api: ApiClient) {
  return {
    login: async (input: StaffLoginInput, captcha: string | null) => {
      const done = await api.post<StaffSignedIn>('/staff/auth/login', input, { captcha })
      api.setSession(done)
      return done
    },
    logout: async () => {
      try {
        await api.post<void>('/staff/auth/logout')
      } finally {
        api.clear()
      }
    },
    changePassword: (input: PasswordChangeInput) =>
      api.post<void>('/staff/auth/password', input, { auth: true }),
    restore: () => api.refresh(),
    onSession: (listener: (event: SessionEvent) => void) => api.subscribe(listener),
    me: () => api.get<StaffMe>('/staff/me', { auth: true }),
    /** The client behind this session: the dashboard's other endpoint groups (team ...) share its token. */
    client: api,
  }
}

export type CustomerAuth = ReturnType<typeof customerAuth>
export type StaffAuth = ReturnType<typeof staffAuth>
