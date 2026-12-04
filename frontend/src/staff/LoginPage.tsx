// Sign in to the team dashboard: the mobile number the admin registered and the password. A temporary password
// (a new account, or a new one from the admin) leads straight to "choose your password".
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { Navigate } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Turnstile } from '@/components/ui/Turnstile'
import { showApiError } from '@/features/auth/apiErrors'
import { useCaptcha } from '@/features/auth/useCaptcha'
import { staffLoginSchema, type StaffLoginForm } from '@/lib/validation/forms'

import { Gate } from './Gate'
import { useStaffSession } from './useStaffSession'

export function LoginPage() {
  const { status, me, auth, signedIn, expired } = useStaffSession()
  const captcha = useCaptcha()
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<StaffLoginForm>({ resolver: zodResolver(staffLoginSchema), defaultValues: { phone: '', password: '' } })

  if (status === 'signed-in') return <Navigate to={me?.must_change_password ? '/first-password' : '/'} replace />

  const submit = handleSubmit(async (body) => {
    try {
      await signedIn(await auth.login(body, captcha.token), body.password)
    } catch (error) {
      showApiError(error, setError, ['phone', 'password'])
    } finally {
      captcha.afterAttempt()
    }
  })

  return (
    <Gate title="ادخل لحسابك" note="برقم موبايلك والباسورد. لو نسيت الباسورد، الأدمن يعملك واحد جديد.">
      {errors.root ? <Alert className="mt-6">{errors.root.message}</Alert> : expired && <Alert tone="info" className="mt-6">انتهت جلستك، ادخل تاني.</Alert>}
      <form noValidate onSubmit={submit} className="mt-6 flex flex-col gap-4.5">
        <Field label="رقم الموبايل" type="tel" inputMode="tel" ltr autoComplete="username" placeholder="010 1234 5678" error={errors.phone?.message} {...register('phone')} />
        <Field label="الباسورد" type="password" ltr autoComplete="current-password" error={errors.password?.message} {...register('password')} />
        <Turnstile {...captcha.widget} />
        <Button type="submit" loading={isSubmitting} disabled={!captcha.ready}>
          دخول
        </Button>
      </form>
    </Gate>
  )
}
