import { describe, expect, it } from 'vitest'

import { suggestEmail } from './emailTypos'
import { egyptianMobile, identifierField, newPasswordField, toLatinDigits } from './fields'
import { loginSchema, passwordChangeSchema, registerSchema, resetSchema } from './forms'

const firstError = (r: { success: boolean; error?: { issues: Array<{ message: string }> } }) =>
  r.error?.issues[0]?.message

describe('fields', () => {
  it('reads Arabic and Persian digits', () => {
    expect(toLatinDigits('٠١٠١٢٣٤٥٦٧٨')).toBe('01012345678')
    expect(toLatinDigits('۴۸۱۵۱۶ كود')).toBe('481516 كود')
  })

  it.each([
    ['01012345678', '+201012345678'],
    ['0111 234 5678', '+201112345678'],
    ['+20 122-345-6789', '+201223456789'],
    ['00201512345678', '+201512345678'],
    ['٠١٠١٢٣٤٥٦٧٨', '+201012345678'],
  ])('Egyptian mobile %s → %s', (raw, e164) => {
    expect(egyptianMobile(raw)).toBe(e164)
  })

  it.each(['0101234567', '01312345678', '0225551234', '+447700900123', 'abc'])('not an Egyptian mobile: %s', (raw) => {
    expect(egyptianMobile(raw)).toBeNull()
  })

  it('password rule = the API rule, same messages', () => {
    expect(newPasswordField.safeParse('Daleel2026').success).toBe(true)
    expect(newPasswordField.safeParse('دليل2026x').success).toBe(true) // Arabic letters count as letters
    expect(firstError(newPasswordField.safeParse('Dal2026'))).toBe('الباسورد لازم يكون من 8 لـ 128 حرف.')
    expect(firstError(newPasswordField.safeParse('12345678'))).toBe('الباسورد لازم يكون فيه حرف ورقم على الأقل.')
    expect(firstError(newPasswordField.safeParse('abcdefgh'))).toBe('الباسورد لازم يكون فيه حرف ورقم على الأقل.')
  })

  it('the login box takes an email or a phone, normalized', () => {
    expect(identifierField.parse('  Sara.Mostafa@Gmail.com ')).toBe('sara.mostafa@gmail.com')
    expect(identifierField.parse('010 1234 5678')).toBe('+201012345678')
    expect(firstError(identifierField.safeParse('sara@'))).toBe('الإيميل مش مظبوط.')
    expect(firstError(identifierField.safeParse('12345'))).toBe('اكتب إيميل أو رقم موبايل صحيح.')
    expect(firstError(identifierField.safeParse('   '))).toBe('اكتب إيميلك أو رقم موبايلك.')
  })
})

describe('forms', () => {
  it('register: the output is exactly the API body', () => {
    const body = registerSchema.parse({
      full_name: '  سارة   مصطفى ',
      email: 'Sara.Mostafa@Gmail.com',
      phone: '010 1234 5678',
      password: 'Daleel2026',
      password_confirm: 'Daleel2026',
      marketing_opt_in: true,
    })
    expect(body).toEqual({
      full_name: 'سارة مصطفى',
      email: 'sara.mostafa@gmail.com',
      phone: '+201012345678',
      password: 'Daleel2026',
      marketing_opt_in: true,
    }) // no password_confirm: it never leaves the page
  })

  it('register: the password typed twice must match', () => {
    const form = { full_name: 'سارة مصطفى', email: 'sara@gmail.com', phone: '01012345678', password: 'Daleel2026', marketing_opt_in: false }
    const r = registerSchema.safeParse({ ...form, password_confirm: 'Daleel2062' })
    expect(r.error?.issues).toMatchObject([{ path: ['password_confirm'], message: 'الباسوردين مش زي بعض، اكتبه تاني.' }])
    // a password that breaks the rule gets ONE message (the rule), not "they differ" on top
    const weak = registerSchema.safeParse({ ...form, password: 'short', password_confirm: 'other' })
    expect(weak.error?.issues.map((i) => i.path[0])).toEqual(['password'])
  })

  it('register: the mobile number is required (the sales team calls it)', () => {
    const r = registerSchema.safeParse({ full_name: 'سارة مصطفى', email: 'sara@gmail.com', phone: ' ', password: 'Daleel2026', password_confirm: 'Daleel2026', marketing_opt_in: false })
    expect(r.error?.issues).toMatchObject([{ path: ['phone'], message: 'رقم الموبايل مطلوب، علشان فريق المبيعات يقدر يتواصل معاك.' }])
  })

  it('register: every bad field gets its own message', () => {
    const r = registerSchema.safeParse({
      full_name: 'س',
      email: 'x@',
      phone: '0123',
      password: 'short',
      password_confirm: 'short',
      marketing_opt_in: false,
    })
    const byField = Object.fromEntries((r.error?.issues ?? []).map((i) => [i.path[0], i.message]))
    expect(byField).toEqual({
      full_name: 'اكتب اسمك (من حرفين لـ 80 حرف).',
      email: 'الإيميل مش مظبوط.',
      phone: 'اكتب رقم موبايل صحيح، مثلًا 01012345678.',
      password: 'الباسورد لازم يكون من 8 لـ 128 حرف.',
    })
  })

  it('login never explains the password rule (only "not empty")', () => {
    expect(loginSchema.safeParse({ identifier: 'sara@gmail.com', password: '1' }).success).toBe(true)
    expect(firstError(loginSchema.safeParse({ identifier: 'sara@gmail.com', password: '' }))).toBe('اكتب الباسورد.')
  })

  it('reset: the code accepts Arabic digits and spaces', () => {
    expect(resetSchema.parse({ code: '٤٨١ ٥١٦', new_password: 'NewPass2026', new_password_confirm: 'NewPass2026' })).toEqual({
      code: '481516',
      new_password: 'NewPass2026',
    })
    expect(firstError(resetSchema.safeParse({ code: '4815', new_password: 'NewPass2026', new_password_confirm: 'NewPass2026' }))).toBe(
      'اكتب الكود اللي وصلك (6 أرقام).',
    )
  })

  it('a new password must differ from the temporary one', () => {
    const r = passwordChangeSchema.safeParse({ current_password: 'Temp1234', new_password: 'Temp1234' })
    expect(r.error?.issues[0]).toMatchObject({ path: ['new_password'], message: 'اختار باسورد جديد غير المؤقت.' })
  })
})

describe('suggestEmail', () => {
  it.each([
    ['medowasef@gmial.com', 'medowasef@gmail.com'], // swapped letters
    ['sara@gmail.con', 'sara@gmail.com'],
    ['sara@hotmial.com', 'sara@hotmail.com'],
    ['sara@yaho.com', 'sara@yahoo.com'],
    ['sara@outlok.com', 'sara@outlook.com'],
  ])('%s → %s', (typed, suggested) => {
    expect(suggestEmail(typed)).toBe(suggested)
  })

  it.each(['sara@gmail.com', 'sara@zawolf.ai', 'sara@daleel.example', 'sara', 'sara@'])('no hint for %s', (typed) => {
    expect(suggestEmail(typed)).toBeNull()
  })
})
