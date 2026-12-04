import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { Controller, useForm, useWatch } from 'react-hook-form'
import { Navigate, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { OtpInput } from '@/components/ui/OtpInput'
import { PasswordStrength } from '@/components/ui/PasswordStrength'
import { isApiError } from '@/lib/api'
import { resetSchema, type ResetBody, type ResetForm } from '@/lib/validation/forms'

import { showApiError } from './apiErrors'
import { CodeHeader } from './CodeHeader'
import { codeStepOf, type CodeStep } from './flow'
import { ResendCode } from './ResendCode'

/** After "forgot password": the code + the new password together. Success signs them in on this device and the API
 *  ends every other session. Opened without a code behind it → back to the forgot form. */
export function ResetPage() {
  const { state } = useLocation()
  const step = codeStepOf(state)
  return step ? <ResetWithCode step={step} /> : <Navigate to="/forgot-password" replace />
}

function ResetWithCode({ step }: { step: CodeStep }) {
  const { auth, signedIn } = useSession()
  const [sent, setSent] = useState(step.sent)
  const {
    register,
    handleSubmit,
    setError,
    clearErrors,
    setValue,
    control,
    formState: { errors, isSubmitting },
  } = useForm<ResetForm, unknown, ResetBody>({
    resolver: zodResolver(resetSchema),
    defaultValues: { code: '', new_password: '', new_password_confirm: '' },
  })
  const password = useWatch({ control, name: 'new_password' })

  const submit = handleSubmit(async (body) => {
    try {
      signedIn(await auth.reset({ identifier: step.contact, ...body }))
    } catch (error) {
      if (isApiError(error) && error.code.startsWith('code_')) {
        setError('code', { message: error.message }) // wrong / used-up code: under the boxes
        setValue('code', '')
      } else {
        showApiError(error, setError, ['new_password'])
      }
    }
  })

  return (
    <div className="animate-rise">
      <CodeHeader title="باسورد جديد" to={sent.to} minutes={Math.round(sent.expires_in_s / 60)} />
      {errors.root && <Alert className="mt-6">{errors.root.message}</Alert>}
      <form noValidate onSubmit={submit} className="mt-7.5 flex flex-col gap-5">
        <div>
          <Controller
            control={control}
            name="code"
            render={({ field }) => (
              <OtpInput value={field.value} onChange={field.onChange} error={Boolean(errors.code)} autoFocus />
            )}
          />
          {errors.code && (
            <p role="alert" className="mt-2 text-center text-[13px] text-late-text">
              {errors.code.message}
            </p>
          )}
          <div className="text-center">
            <ResendCode
              waitSeconds={sent.resend_after_s}
              send={(captcha) => auth.forgot(step.contact, captcha)}
              onSent={(next) => {
                setSent(next)
                clearErrors('code')
              }}
            />
          </div>
        </div>
        <div>
          <Field
            label="الباسورد الجديد"
            type="password"
            ltr
            autoComplete="new-password"
            error={errors.new_password?.message}
            {...register('new_password')}
          />
          {!errors.new_password && <PasswordStrength password={password} />}
        </div>
        <Field
          label="اكتب الباسورد الجديد تاني"
          type="password"
          ltr
          autoComplete="new-password"
          error={errors.new_password_confirm?.message}
          {...register('new_password_confirm')}
        />
        <Button type="submit" loading={isSubmitting}>
          غيّر الباسورد وادخل
        </Button>
      </form>
    </div>
  )
}