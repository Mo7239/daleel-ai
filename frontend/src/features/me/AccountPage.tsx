// بياناتي: five cards, each saved on its own — the name and mobile number, the email (changed with a code), the
// password (the other devices are signed out), the signed-in devices, the marketing emails, and asking for the data
// to be deleted (a request to القسم المختص, never on the spot). Every rule is the API's; the page shows its answers.
import { zodResolver } from '@hookform/resolvers/zod'
import { useEffect, useMemo, useState } from 'react'
import { useForm } from 'react-hook-form'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { OtpInput } from '@/components/ui/OtpInput'
import { showApiError } from '@/features/auth/apiErrors'
import { isApiError, meApi, type AccountPage as Page, type CodeSent, type Customer } from '@/lib/api'
import {
  accountPasswordSchema,
  emailChangeSchema,
  profileSchema,
  type AccountPasswordBody,
  type AccountPasswordForm,
  type EmailChangeBody,
  type EmailChangeForm,
  type ProfileBody,
  type ProfileForm,
} from '@/lib/validation/forms'

import { DeletionCard, DevicesCard, MarketingCard } from './AccountMore'
import { Card, Verified } from './Card'

type Load = { status: 'loading' } | { status: 'ready'; page: Page } | { status: 'error'; message: string }

export function AccountPage() {
  const { auth, updated } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [load, setLoad] = useState<Load>({ status: 'loading' })

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .account(ctrl.signal)
      .then((page) => setLoad({ status: 'ready', page }))
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setLoad({ status: 'error', message: isApiError(e) ? e.message : 'مقدرناش نجيب بياناتك دلوقتي.' })
      })
    return () => ctrl.abort()
  }, [api])

  const changed = (customer: Customer) => {
    updated(customer) // the header's name follows
    setLoad((l) => (l.status === 'ready' ? { status: 'ready', page: { ...l.page, customer } } : l))
  }

  return (
    <section aria-labelledby="account-title" className="mt-7">
      <h1 id="account-title" className="font-kufi text-[28px] font-bold sm:text-[32px]">
        بياناتي
      </h1>
      <p className="mt-1 text-sm text-muted">بياناتك، والأمان، والرسايل اللي بتوصلك.</p>
      {load.status === 'loading' && <p className="py-16 text-center text-muted">بنجيب بياناتك…</p>}
      {load.status === 'error' && <Alert className="mt-6">{load.message}</Alert>}
      {load.status === 'ready' && (
        <div className="mt-6 grid gap-5 lg:grid-cols-2">
          <ProfileCard customer={load.page.customer} onSaved={changed} />
          <EmailCard customer={load.page.customer} onSaved={changed} />
          <PasswordCard />
          <DevicesCard />
          <MarketingCard customer={load.page.customer} onSaved={(marketing) => changed({ ...load.page.customer, ...marketing })} />
          <DeletionCard deletion={load.page.deletion} />
        </div>
      )}
    </section>
  )
}

function ProfileCard({ customer, onSaved }: { customer: Customer; onSaved: (c: Customer) => void }) {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [done, setDone] = useState(false)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting, isDirty },
    reset,
  } = useForm<ProfileForm, unknown, ProfileBody>({
    resolver: zodResolver(profileSchema),
    defaultValues: { full_name: customer.full_name, phone: customer.phone ? localPhone(customer.phone) : '' },
  })
  const submit = handleSubmit(async (body) => {
    setDone(false)
    try {
      const saved = await api.updateProfile(body)
      onSaved(saved)
      reset({ full_name: saved.full_name, phone: saved.phone ? localPhone(saved.phone) : '' })
      setDone(true)
    } catch (error) {
      showApiError(error, setError, ['full_name', 'phone'])
    }
  })
  return (
    <Card id="profile-title" title="الاسم والموبايل" note="دليل بيناديك باسمك الأول، وفريق المبيعات بيكلمك على الرقم ده.">
      <form noValidate onSubmit={submit} className="flex flex-col gap-4">
        {errors.root && <Alert>{errors.root.message}</Alert>}
        {done && !isDirty && <Alert tone="info">اتحفظ.</Alert>}
        <Field label="اسمك" autoComplete="name" error={errors.full_name?.message} {...register('full_name')} />
        <Field
          label={
            <>
              الموبايل {customer.phone && <Verified yes={customer.phone_verified} />}
            </>
          }
          type="tel"
          ltr
          inputMode="tel"
          autoComplete="tel"
          placeholder="010 1234 5678"
          hint="تأكيد الرقم برسالة SMS هيبقى متاح قريب."
          error={errors.phone?.message}
          {...register('phone')}
        />
        <Button fit type="submit" loading={isSubmitting} disabled={!isDirty}>
          احفظ
        </Button>
      </form>
    </Card>
  )
}

function EmailCard({ customer, onSaved }: { customer: Customer; onSaved: (c: Customer) => void }) {
  const { auth } = useSession()
  const [open, setOpen] = useState(false)
  const [sent, setSent] = useState<{ to: string; info: CodeSent } | null>(null)
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [codeError, setCodeError] = useState<string | null>(null)
  const [done, setDone] = useState(false)
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<EmailChangeForm, unknown, EmailChangeBody>({ resolver: zodResolver(emailChangeSchema), defaultValues: { email: '' } })

  const start = handleSubmit(async ({ email }) => {
    try {
      setSent({ to: email, info: await auth.startEmail(email) })
      setCode('')
      setCodeError(null)
    } catch (error) {
      showApiError(error, setError, ['email'])
    }
  })

  const confirm = async (value: string) => {
    if (!sent) return
    setBusy(true)
    setCodeError(null)
    try {
      onSaved(await auth.confirmEmail(sent.to, value))
      setSent(null)
      setOpen(false)
      reset()
      setDone(true)
    } catch (e) {
      setCodeError(isApiError(e) ? e.message : 'مقدرناش نتأكد من الكود. جرّب تاني.')
      setCode('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card id="email-title" title="الإيميل" note="عليه كود الدخول، وتأكيد المعاينات، والتنبيهات المهمة.">
      <p dir="ltr" className="flex items-center justify-end gap-2 text-[15px] text-cream">
        {customer.email && <Verified yes={customer.email_verified} />}
        <span>{customer.email ?? '—'}</span>
      </p>
      {done && (
        <Alert tone="info" className="mt-4">
          الإيميل الجديد اتأكد، ومن دلوقتي بتدخل بيه.
        </Alert>
      )}
      {!open && (
        <Button fit variant="secondary" className="mt-4" onClick={() => (setOpen(true), setDone(false))}>
          غيّر الإيميل
        </Button>
      )}
      {open && !sent && (
        <form noValidate onSubmit={start} className="mt-4 flex flex-col gap-4">
          {errors.root && <Alert>{errors.root.message}</Alert>}
          <Field label="الإيميل الجديد" type="email" ltr autoComplete="email" error={errors.email?.message} {...register('email')} />
          <div className="flex gap-2.5">
            <Button fit type="submit" loading={isSubmitting}>
              ابعت كود
            </Button>
            <Button fit variant="secondary" onClick={() => (setOpen(false), reset())}>
              رجوع
            </Button>
          </div>
        </form>
      )}
      {open && sent && (
        <div className="mt-4 flex flex-col gap-4">
          <p className="text-sm text-soft">
            بعتنا كود لـ <bdi dir="ltr">{sent.info.to}</bdi>. اكتبه هنا، والإيميل القديم يفضل شغال لحد ما يتأكد.
          </p>
          <div dir="ltr">
            <OtpInput value={code} onChange={setCode} onComplete={(v) => void confirm(v)} error={codeError !== null} disabled={busy} autoFocus />
          </div>
          {codeError && <Alert>{codeError}</Alert>}
          <Button fit variant="secondary" onClick={() => setSent(null)}>
            غيّر الإيميل اللي كتبته
          </Button>
        </div>
      )}
    </Card>
  )
}

function PasswordCard() {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [ended, setEnded] = useState<number | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<AccountPasswordForm, unknown, AccountPasswordBody>({
    resolver: zodResolver(accountPasswordSchema),
    defaultValues: { current_password: '', new_password: '', new_password_confirm: '' },
  })
  const submit = handleSubmit(async (body) => {
    setEnded(null)
    try {
      setEnded((await api.changePassword(body.current_password, body.new_password)).ended)
      reset()
    } catch (error) {
      if (isApiError(error, 'wrong_password')) setError('current_password', { message: error.message })
      else if (isApiError(error, 'weak_password')) setError('new_password', { message: error.message })
      else showApiError(error, setError, ['current_password', 'new_password'])
    }
  })
  return (
    <Card id="password-title" title="الباسورد" note="لما تغيّره، بنخرّج أي جهاز تاني داخل بحسابك، وبنبعتلك إيميل.">
      <form noValidate onSubmit={submit} className="flex flex-col gap-4">
        {errors.root && <Alert>{errors.root.message}</Alert>}
        {ended !== null && (
          <Alert tone="info">{ended > 0 ? `اتغير الباسورد، وخرّجنا ${ended === 1 ? 'جهاز تاني' : `${ended} أجهزة تانية`}.` : 'اتغير الباسورد.'}</Alert>
        )}
        <Field label="الباسورد الحالي" type="password" ltr autoComplete="current-password" error={errors.current_password?.message} {...register('current_password')} />
        <Field label="الباسورد الجديد" type="password" ltr autoComplete="new-password" error={errors.new_password?.message} {...register('new_password')} />
        <Field label="اكتبه تاني" type="password" ltr autoComplete="new-password" error={errors.new_password_confirm?.message} {...register('new_password_confirm')} />
        <Button fit variant="secondary" type="submit" loading={isSubmitting}>
          غيّر الباسورد
        </Button>
      </form>
    </Card>
  )
}

/** "+201012345678" → "01012345678" (how people write it in Egypt). */
function localPhone(e164: string): string {
  return e164.startsWith('+20') ? `0${e164.slice(3)}` : e164
}
