import { zodResolver } from '@hookform/resolvers/zod'
import { useForm } from 'react-hook-form'
import { Link, useLocation, useNavigate } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { Turnstile } from '@/components/ui/Turnstile'
import { forgotSchema, type ForgotBody, type ForgotForm } from '@/lib/validation/forms'

import { showApiError } from './apiErrors'
import { fromOf, type CodeStep } from './flow'
import { useCaptcha } from './useCaptcha'

/** The API answers the same whether the account exists or not — so does this page: always on to the code step. */
export function ForgotPage() {
  const { auth } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const captcha = useCaptcha()
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<ForgotForm, unknown, ForgotBody>({ resolver: zodResolver(forgotSchema), defaultValues: { identifier: '' } })

  const submit = handleSubmit(async ({ identifier }) => {
    try {
      const sent = await auth.forgot(identifier, captcha.token)
      const step: CodeStep = { contact: identifier, sent, from: fromOf(location.state) }
      navigate('/reset-password', { state: step })
    } catch (error) {
      showApiError(error, setError, ['identifier'])
    } finally {
      captcha.afterAttempt()
    }
  })

  return (
    <div className="animate-rise">
      <h1 className="font-kufi text-[38px] font-bold">ولا يهمك</h1>
      <p className="mt-2.5 text-base leading-8 text-muted">
        اكتب الإيميل اللي سجلت بيه، ولو الحساب موجود هيوصلك كود تغيّر بيه الباسورد.
      </p>
      {errors.root && <Alert className="mt-6">{errors.root.message}</Alert>}
      <form noValidate onSubmit={submit} className="mt-6.5 flex flex-col gap-5.5">
        <Field
          label="الإيميل أو الموبايل"
          ltr
          autoComplete="username"
          placeholder="sara@gmail.com"
          error={errors.identifier?.message}
          {...register('identifier')}
        />
        <Turnstile {...captcha.widget} />
        <Button type="submit" loading={isSubmitting} disabled={!captcha.ready}>
          ابعتلي الكود
        </Button>
      </form>
      <p className="mt-4.5 text-[13px] leading-7 text-faint">
        بعد ما تغيّر الباسورد هنخرّجك من كل الأجهزة التانية، عشان لو حد كان داخل على حسابك.
      </p>
      <Link to="/login" state={location.state} className="mt-3.5 inline-block text-sm text-bronze hover:text-cream">
        رجوع للدخول
      </Link>
    </div>
  )
}