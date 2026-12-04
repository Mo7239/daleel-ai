// Changing your own password (any time): the current one, the new one twice. The other devices are signed out.
import { zodResolver } from '@hookform/resolvers/zod'
import { useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { PasswordStrength } from '@/components/ui/PasswordStrength'
import { showApiError } from '@/features/auth/apiErrors'
import { isApiError } from '@/lib/api'
import { accountPasswordSchema, type AccountPasswordBody, type AccountPasswordForm } from '@/lib/validation/forms'

import { useStaffSession } from './useStaffSession'

export function PasswordPage() {
  const { auth } = useStaffSession()
  const [done, setDone] = useState(false)
  const {
    register,
    handleSubmit,
    setError,
    reset,
    control,
    formState: { errors, isSubmitting },
  } = useForm<AccountPasswordForm, unknown, AccountPasswordBody>({
    resolver: zodResolver(accountPasswordSchema),
    defaultValues: { current_password: '', new_password: '', new_password_confirm: '' },
  })
  const password = useWatch({ control, name: 'new_password' }) ?? ''
  const submit = handleSubmit(async (body) => {
    setDone(false)
    try {
      await auth.changePassword(body)
      reset()
      setDone(true)
    } catch (error) {
      if (isApiError(error, 'weak_password')) setError('new_password', { message: error.message })
      else showApiError(error, setError, ['current_password', 'new_password'])
    }
  })
  return (
    <div className="mx-auto max-w-[520px]">
      <h1 className="font-kufi text-[28px] font-bold">الباسورد</h1>
      <p className="mt-1.5 text-sm text-muted">لما تغيّره، أي جهاز تاني داخل بحسابك بيخرج.</p>
      <form noValidate onSubmit={submit} className="mt-6 flex flex-col gap-4.5 rounded-2xl border border-line bg-card p-6">
        {errors.root && <Alert>{errors.root.message}</Alert>}
        {done && <Alert tone="info">اتغير الباسورد.</Alert>}
        <Field label="الباسورد الحالي" type="password" ltr autoComplete="current-password" error={errors.current_password?.message} {...register('current_password')} />
        <div>
          <Field label="الباسورد الجديد" type="password" ltr autoComplete="new-password" error={errors.new_password?.message} {...register('new_password')} />
          <PasswordStrength password={password} />
        </div>
        <Field label="اكتبه تاني" type="password" ltr autoComplete="new-password" error={errors.new_password_confirm?.message} {...register('new_password_confirm')} />
        <Button fit type="submit" loading={isSubmitting}>
          غيّر الباسورد
        </Button>
      </form>
    </div>
  )
}
