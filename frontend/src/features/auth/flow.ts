// What one auth page hands the next through the router (never the URL: no email in the address bar or history).
import type { CodeSent } from '@/lib/api'

/** register → verify, forgot → reset: who the code went to, and the API's answer about it. */
export type CodeStep = { contact: string; sent: CodeSent; from?: string }

/** Where to go after signing in: only a path inside our site ("/units/C-121"), never "//evil.example". */
export function fromOf(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from
  return typeof from === 'string' && from.startsWith('/') && !from.startsWith('//') ? from : '/'
}

/** Why a visitor landed on the login / register page, from where they were heading (null = they came on their own).
 *  Shown above the form, so being sent here never feels like an error. */
export function whyAccount(from: string, reason: string | null = null): string | null {
  if (reason === 'favorite') return 'علشان تحفظ الوحدة في المفضلة، ادخل بحسابك أو اعمل حساب مجاني في دقيقة.'
  if (from.startsWith('/units/')) return 'علشان تشوف تفاصيل الوحدة وتحجز معاينة، ادخل بحسابك أو اعمل حساب مجاني في دقيقة.'
  if (from.startsWith('/chat?claim=1')) return 'ادخل بحسابك أو اعمل حساب مجاني، والمحادثة اللي بدأتها مع دليل هتتنقل لحسابك.'
  if (from.startsWith('/chat/')) return 'علشان تفتح محادثاتك مع دليل، ادخل بحسابك.'
  return null
}

/** The `reason` a page put in the router state when it sent a visitor to sign in (the heart: "favorite"). */
export function reasonOf(state: unknown): string | null {
  const reason = (state as { reason?: unknown } | null)?.reason
  return typeof reason === 'string' ? reason : null
}

/** The CodeStep in the router state, or null (page opened directly, or after a browser refresh). */
export function codeStepOf(state: unknown): CodeStep | null {
  const s = state as Partial<CodeStep> | null
  return s && typeof s.contact === 'string' && typeof s.sent?.to === 'string' ? (s as CodeStep) : null
}
