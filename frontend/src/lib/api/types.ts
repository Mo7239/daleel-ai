// The API's request and response bodies, mirrored from backend/src/daleel/api/schemas.py.
// Field names stay snake_case exactly as the API sends them: no renaming layer to keep in sync.

export type ContactKind = 'email' | 'phone'
export type NotifyChannel = 'email' | 'sms' | 'whatsapp'
export type StaffRole = 'staff' | 'admin'

/** Output after any "send me a code": the same shape whether or not anything was really sent. */
export type CodeSent = {
  to: string // masked: "s***@gmail.com"
  expires_in_s: number
  resend_after_s: number
}

/** Output: the access token (memory only). The refresh token never appears here — it lives in the cookie. */
export type Access = {
  access_token: string
  access_expires_at: string // ISO date
  token_type: 'Bearer'
}

/** Output: the customer's own account. */
export type Customer = {
  id: string
  full_name: string
  first_name: string
  email: string | null
  email_verified: boolean
  phone: string | null
  phone_verified: boolean
  notify_channel: NotifyChannel
  marketing_email: boolean
  marketing_whatsapp: boolean
}

export type SignedIn = Access & { customer: Customer }

export type StaffSignedIn = Access & {
  role: StaffRole
  first_name: string
  must_change_password: boolean // true → "choose your password" before anything else
}

/** Output: GET /staff/me — the dashboard's header (name, role) and whether the temporary password is still in use. */
export type StaffMe = { id: string; full_name: string; phone: string | null; role: StaffRole; must_change_password: boolean }

/** Output: one signed-in device on the "devices" page. */
export type Device = {
  id: string
  created_at: string
  last_used_at: string
  user_agent: string | null
  ip: string | null
  current: boolean
}

// ---------------------------------------------------------------- inputs
export type RegisterInput = {
  full_name: string
  email?: string
  phone?: string
  password: string
  marketing_opt_in?: boolean
}
export type ContactInput = { kind?: ContactKind; contact: string }
export type CodeInput = ContactInput & { code: string }
export type LoginInput = { identifier: string; password: string }
export type ResetInput = { identifier: string; code: string; new_password: string }
export type StaffLoginInput = { phone: string; password: string } // the mobile number the admin registered
export type PasswordChangeInput = { current_password: string; new_password: string }
