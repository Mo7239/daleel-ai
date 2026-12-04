import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { Link, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Turnstile } from '@/components/ui/Turnstile'
import { loginSchema, type LoginBody, type LoginForm } from '@/lib/validation/forms'

import { showApiError } from './apiErrors'
import { AuthTabs } from './AuthTabs'
import { fromOf, reasonOf, whyAccount } from './flow'
import { useCaptcha } from './useCaptcha'

export function LoginPage() {
  const { auth, signedIn, expired } = useSession()
  const { state } = useLocation()
  const captcha = useCaptcha()
  const why = whyAccount(fromOf(state), reasonOf(state))
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<LoginForm, unknown, LoginBody>({
    resolver: zodResolver(loginSchema),
    defaultValues: { identifier: '', password: '' },
  })

  const submit = handleSubmit(async (body) => {
    try {
      signedIn(await auth.login(body, captcha.token)) // GuestOnly then sends them where they were heading
    } catch (error) {
      showApiError(error, setError, ['identifier', 'password'])
    } finally {
      captcha.afterAttempt()
    }
  })

  return (
    <div className="animate-rise">
      <AuthTabs />
      <h1 className="font-kufi text-[40px] font-bold">أهلًا بيك تاني</h1>
      <p className="mt-2.5 text-base text-muted">ادخل بالإيميل أو الموبايل المتأكد.</p>

      {errors.root ? (
        <Alert className="mt-6">{errors.root.message}</Alert>
      ) : (
        (expired || why) && (
          <Alert tone="info" className="mt-6">
            {expired ? 'انتهت جلستك، ادخل تاني.' : why}
          </Alert>
        )
      )}

      <form noValidate onSubmit={submit} className="mt-6 flex flex-col gap-4.5">
        <Field
          label="الإيميل أو الموبايل"
          ltr
          autoComplete="username"
          placeholder="sara@gmail.com"
          error={errors.identifier?.message}
          {...register('identifier')}
        />
        <Field
          label="الباسورد"
          type="password"
          ltr
          autoComplete="current-password"
          aside={
            <Link to="/forgot-password" state={state} className="text-[13px] text-bronze hover:text-cream">
              نسيت الباسورد؟
            </Link>
          }
          error={errors.password?.message}
          {...register('password')}
        />
        <Turnstile {...captcha.widget} />
        <Button type="submit" loading={isSubmitting} disabled={!captcha.ready}>
          دخول
        </Button>
      </form>
    </div>
  )
}
