// "Choose your password": the only page a temporary password opens (the API refuses everything else until then).
// The new password is typed twice. Right after signing in the temporary one is still in memory, so it isn't asked
// again; after a reload it is (it's the proof that this is really them).
import { zodResolver } from '@hookform/resolvers/zod'
import { useForm, useWatch } from 'react-hook-form'
import { Navigate, useNavigate } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Field } from '@/components/ui/Field'
import { PasswordStrength } from '@/components/ui/PasswordStrength'
import { isApiError } from '@/lib/api'
import { showApiError } from '@/features/auth/apiErrors'
import { accountPasswordSchema, type AccountPasswordBody, type AccountPasswordForm } from '@/lib/validation/forms'

import { Gate } from './Gate'
import { useStaffSession } from './useStaffSession'

export function FirstPasswordPage() {
  const { status, me, auth, temporary, passwordChanged, signOut } = useStaffSession()
  const navigate = useNavigate()
  const {
    register,
    handleSubmit,
    setError,
    control,
    formState: { errors, isSubmitting },
  } = useForm<AccountPasswordForm, unknown, AccountPasswordBody>({
    resolver: zodResolver(accountPasswordSchema),
    defaultValues: { current_password: temporary ?? '', new_password: '', new_password_confirm: '' },
  })

  const password = useWatch({ control, name: 'new_password' }) ?? ''

  if (status === 'loading') return null
  if (status === 'signed-out') return <Navigate to="/login" replace />
  if (me && !me.must_change_password) return <Navigate to="/" replace />

  const submit = handleSubmit(async (body) => {
    try {
      await auth.changePassword(body)
      await passwordChanged()
      navigate('/', { replace: true })
    } catch (error) {
      if (isApiError(error, 'weak_password')) setError('new_password', { message: error.message })
      else showApiError(error, setError, ['current_password', 'new_password'])
    }
  })

  return (
    <Gate title={`أهلًا ${me?.full_name.split(' ')[0] ?? ''}، اختار باسوردك`} note="الباسورد اللي معاك مؤقت. اختار باسورد جديد تفتكره، واكتبه مرتين، وبعدها تدخل على اللوحة.">
      {errors.root && <Alert className="mt-6">{errors.root.message}</Alert>}
      <form noValidate onSubmit={submit} className="mt-6 flex flex-col gap-4.5">
        {temporary === null && (
          <Field label="الباسورد المؤقت" type="password" ltr autoComplete="current-password" error={errors.current_password?.message} {...register('current_password')} />
        )}
        <div>
          <Field label="الباسورد الجديد" type="password" ltr autoComplete="new-password" error={errors.new_password?.message} {...register('new_password')} />
          <PasswordStrength password={password} />
        </div>
        <Field label="اكتبه تاني" type="password" ltr autoComplete="new-password" error={errors.new_password_confirm?.message} {...register('new_password_confirm')} />
        <Button type="submit" loading={isSubmitting}>
          احفظ وادخل
        </Button>
        <button type="button" onClick={() => void signOut()} className="cursor-pointer text-sm text-muted hover:text-cream">
          خروج
        </button>
      </form>
    </Gate>
  )
}
