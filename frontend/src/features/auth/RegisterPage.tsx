import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { useLocation, useNavigate } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { PasswordStrength } from '@/components/ui/PasswordStrength'
import { Turnstile } from '@/components/ui/Turnstile'
import { suggestEmail } from '@/lib/validation/emailTypos'
import { registerSchema, type RegisterBody, type RegisterForm } from '@/lib/validation/forms'

import { showApiError } from './apiErrors'
import { AuthTabs } from './AuthTabs'
import { fromOf, reasonOf, whyAccount, type CodeStep } from './flow'
import { useCaptcha } from './useCaptcha'

export function RegisterPage() {
  const { auth } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const why = whyAccount(fromOf(location.state), reasonOf(location.state))
  const captcha = useCaptcha()
  const {
    register,
    handleSubmit,
    setError,
    setValue,
    control,
    formState: { errors, isSubmitting },
  } = useForm<RegisterForm, unknown, RegisterBody>({
    resolver: zodResolver(registerSchema),
    defaultValues: { full_name: '', email: '', phone: '', password: '', password_confirm: '', marketing_opt_in: false },
  })
  const [email, password] = useWatch({ control, name: ['email', 'password'] })
  const suggestion = errors.email ? null : suggestEmail(email)

  const submit = handleSubmit(async (body) => {
    try {
      const sent = await auth.register(body, captcha.token)
      const step: CodeStep = { contact: body.email, sent, from: fromOf(location.state) }
      navigate('/verify', { state: step })
    } catch (error) {
      showApiError(error, setError, ['full_name', 'email', 'phone', 'password'])
    } finally {
      captcha.afterAttempt()
    }
  })

  return (
    <div className="animate-rise">
      <AuthTabs />
      <h1 className="font-kufi text-[40px] font-bold">يلا نبدأ</h1>
      <p className="mt-2.5 text-base text-muted">دقيقة واحدة، وتكمّل مع دليل من غير ما تعيد أي حاجة.</p>
      {errors.root ? (
        <Alert className="mt-6">{errors.root.message}</Alert>
      ) : (
        why && (
          <Alert tone="info" className="mt-6">
            {why}
          </Alert>
        )
      )}

      <form noValidate onSubmit={submit} className="mt-6.5 flex flex-col gap-4">
        <Field label="اسمك" autoComplete="name" error={errors.full_name?.message} {...register('full_name')} />
        <Field
          label="الإيميل"
          type="email"
          ltr
          autoComplete="email"
          placeholder="sara@gmail.com"
          error={errors.email?.message}
          hint={
            suggestion && (
              <>
                قصدك{' '}
                <button
                  type="button"
                  className="cursor-pointer font-semibold text-bronze underline-offset-4 hover:underline"
                  onClick={() => setValue('email', suggestion, { shouldValidate: true })}
                >
                  <bdi>{suggestion}</bdi>
                </button>
                ؟
              </>
            )
          }
          {...register('email')}
        />
        <Field
          label={
            <>
              الموبايل <span className="font-normal text-faint">(علشان فريق المبيعات يتواصل معاك)</span>
            </>
          }
          type="tel"
          ltr
          inputMode="tel"
          autoComplete="tel"
          placeholder="010 1234 5678"
          error={errors.phone?.message}
          {...register('phone')}
        />
        <div>
          <Field
            label="الباسورد"
            type="password"
            ltr
            autoComplete="new-password"
            error={errors.password?.message}
            {...register('password')}
          />
          {!errors.password && <PasswordStrength password={password} />}
        </div>
        <Field
          label="اكتب الباسورد تاني"
          type="password"
          ltr
          autoComplete="new-password"
          error={errors.password_confirm?.message}
          {...register('password_confirm')}
        />

        <fieldset>
          <legend className="mb-2 text-sm font-medium text-soft">تحب التذكيرات توصلك على</legend>
          <div className="flex gap-2">
            <Channel label="الإيميل" active />
            <Channel label="SMS" />
            <Channel label="واتساب" />
          </div>
        </fieldset>

        <label className="flex cursor-pointer items-start gap-3 text-sm leading-7 text-soft">
          <input type="checkbox" className="mt-1.5 size-5 accent-bronze-line" {...register('marketing_opt_in')} />
          ابعتولي العروض الجديدة على الإيميل. (تقدر تقفلها في أي وقت)
        </label>

        <Turnstile {...captcha.widget} />
        <Button type="submit" loading={isSubmitting} disabled={!captcha.ready}>
          ابعتلي كود التأكيد
        </Button>
      </form>
    </div>
  )
}

/** One reminder channel. Only email works in the demo; SMS and WhatsApp are shown as "قريبًا" (not sent to the API:
 *  the account's channel is the contact it was verified with). */
function Channel({ label, active = false }: { label: string; active?: boolean }) {
  return (
    <label
      className={
        active
          ? 'flex h-11.5 flex-1 items-center justify-center gap-2 rounded-xl border border-bronze-line bg-bronze-line/10 text-sm text-cream'
          : 'flex h-11.5 flex-1 cursor-not-allowed items-center justify-center gap-2 rounded-xl border border-line-strong text-sm text-soft opacity-55'
      }
    >
      <input type="radio" name="notify_channel" checked={active} disabled={!active} readOnly className="accent-bronze-line" />
      {label}
      {!active && <span className="rounded-full bg-cream/8 px-2 py-0.5 text-[11px] text-muted">قريبًا</span>}
    </label>
  )
}
