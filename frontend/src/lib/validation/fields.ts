// One rule per field, written to match the API (backend/src/daleel/auth/{passwords,contacts,customers}.py)
// with the SAME Arabic messages — so the page answers instantly and the API never disagrees with it.
// The API stays the judge: these rules are for a quick answer while typing, not for security.
// (Patterns here check the SHAPE of an input — never what a customer means.)
import { z } from 'zod'

export const PASSWORD_MIN = 8
export const PASSWORD_MAX = 128
export const NAME_MIN = 2
export const NAME_MAX = 80

const EASTERN_DIGITS = '٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹' // Arabic-Indic + Persian (phone keyboards type these)

/** "٠١٠١٢٣٤٥٦٧٨" → "01012345678". Every other character stays as it is. */
export function toLatinDigits(text: string): string {
  return text.replace(/[٠-٩۰-۹]/g, (d) => String(EASTERN_DIGITS.indexOf(d) % 10))
}

/** Egyptian mobile in any common form → "+201012345678". null if it isn't one.
 *  Accepts 01012345678, +20 10 1234 5678, 00201012345678, 201012345678, with spaces/dashes, in any digits. */
export function egyptianMobile(raw: string): string | null {
  const compact = toLatinDigits(raw).replace(/[\s\-().]/g, '')
  const local = /^(?:\+20|0020|20)?0?(1[0125]\d{8})$/.exec(compact)?.[1]
  return local ? `+20${local}` : null
}

export const nameField = z
  .string()
  .transform((v) => v.split(/\s+/).filter(Boolean).join(' ')) // "  سارة   مصطفى " → "سارة مصطفى"
  .pipe(
    z
      .string()
      .min(NAME_MIN, { error: `اكتب اسمك (من حرفين لـ ${NAME_MAX} حرف).` })
      .max(NAME_MAX, { error: `اكتب اسمك (من حرفين لـ ${NAME_MAX} حرف).` }),
  )

export const emailField = z
  .string()
  .trim()
  .min(1, { error: 'اكتب إيميلك.' })
  .max(254, { error: 'الإيميل طويل أوي.' })
  .toLowerCase()
  .pipe(z.email({ error: 'الإيميل مش مظبوط.' }))

/** The mobile number (required at sign-up: the sales team calls it). An Egyptian mobile, sent as +20… */
export const phoneField = z
  .string()
  .trim()
  .transform((v, ctx) => {
    if (v === '') {
      ctx.issues.push({ code: 'custom', input: v, message: 'رقم الموبايل مطلوب، علشان فريق المبيعات يقدر يتواصل معاك.' })
      return z.NEVER
    }
    const e164 = egyptianMobile(v)
    if (e164 === null) {
      ctx.issues.push({ code: 'custom', input: v, message: 'اكتب رقم موبايل صحيح، مثلًا 01012345678.' })
      return z.NEVER
    }
    return e164
  })

/** A password someone CHOOSES (signup, reset, change) — the same rule as check_strength. */
export const newPasswordField = z
  .string()
  // abort: one message at a time, in the API's order (length first, then letter + digit)
  .min(PASSWORD_MIN, { error: `الباسورد لازم يكون من ${PASSWORD_MIN} لـ ${PASSWORD_MAX} حرف.`, abort: true })
  .max(PASSWORD_MAX, { error: `الباسورد لازم يكون من ${PASSWORD_MIN} لـ ${PASSWORD_MAX} حرف.`, abort: true })
  .refine((v) => /\p{L}/u.test(v) && /\p{Nd}/u.test(v), { error: 'الباسورد لازم يكون فيه حرف ورقم على الأقل.' })

/** A password someone TYPES to sign in: only "not empty" — never tell a stranger the rule it failed. */
export const currentPasswordField = z
  .string()
  .min(1, { error: 'اكتب الباسورد.' })
  .max(PASSWORD_MAX, { error: 'بيانات الدخول غلط.' })

/** Email or phone in one box (login, forgot password). Sent normalized: lower-case email / +20 phone. */
export const identifierField = z
  .string()
  .trim()
  .min(1, { error: 'اكتب إيميلك أو رقم موبايلك.' })
  .transform((v, ctx) => {
    if (v.includes('@')) {
      const email = emailField.safeParse(v)
      if (email.success) return email.data
      ctx.issues.push({ code: 'custom', input: v, message: 'الإيميل مش مظبوط.' })
      return z.NEVER
    }
    const phone = egyptianMobile(v)
    if (phone) return phone
    ctx.issues.push({ code: 'custom', input: v, message: 'اكتب إيميل أو رقم موبايل صحيح.' })
    return z.NEVER
  })

/** The 6-digit code from the email (Arabic digits welcome). */
export const codeField = z
  .string()
  .transform((v) => toLatinDigits(v).replace(/\s/g, ''))
  .pipe(z.string().regex(/^\d{6}$/, { error: 'اكتب الكود اللي وصلك (6 أرقام).' }))
