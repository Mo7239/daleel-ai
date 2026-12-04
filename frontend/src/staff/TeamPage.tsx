// "الموظفين" (admins only): the team, adding someone, and the three account actions. The admin types the name and
// mobile number; the API generates the temporary password, shown here ONCE to hand over (the API keeps only its
// hash). The admin's own row has no actions: their own password is changed from "الباسورد".
//
//   باسورد جديد   someone forgot theirs: a new temporary one, they are signed out everywhere
//   إيقاف          no sign-in until "تفعيل"; signed out everywhere now
//   مسح            for good (their history stays, as "موظف محذوف"); the number can be used again
import { zodResolver } from '@hookform/resolvers/zod'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Navigate } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Field } from '@/components/ui/Field'
import { Icon } from '@/components/ui/Icon'
import { showApiError } from '@/features/auth/apiErrors'
import { shortDate } from '@/features/me/devices'
import { isApiError, teamApi, type Member, type TemporaryPassword } from '@/lib/api'
import { cx } from '@/lib/cx'
import { teamMemberSchema, type TeamMemberBody, type TeamMemberForm } from '@/lib/validation/forms'

import { Modal } from './Modal'
import { ROLE_AR, STATUS_AR } from './roles'
import { useStaffSession } from './useStaffSession'

type Ask = { kind: 'password' | 'disable' | 'delete'; member: Member } | null

const FAILED = 'مقدرناش نكمل دلوقتي. جرّب تاني.'

export function TeamPage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => teamApi(auth.client), [auth.client])
  const [members, setMembers] = useState<Member[] | null>(null)
  const [loadError, setLoadError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [shown, setShown] = useState<{ password: TemporaryPassword; isNew: boolean } | null>(null)
  const [ask, setAsk] = useState<Ask>(null)
  const [busy, setBusy] = useState(false)
  const [askError, setAskError] = useState<string | null>(null)

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .members(signal)
        .then((r) => setMembers(r.members))
        .catch((e: unknown) => !signal?.aborted && setLoadError(isApiError(e) ? e.message : FAILED)),
    [api],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    return () => ctrl.abort()
  }, [load])

  if (me?.role !== 'admin') return <Navigate to="/" replace />

  const put = (m: Member) => setMembers((list) => list?.map((x) => (x.id === m.id ? m : x)) ?? null)

  const act = async () => {
    if (!ask) return
    setBusy(true)
    setAskError(null)
    try {
      if (ask.kind === 'password') {
        const done = await api.newPassword(ask.member.id)
        put(done.member)
        setShown({ password: done, isNew: false })
      } else if (ask.kind === 'disable') put(await api.disable(ask.member.id))
      else {
        await api.remove(ask.member.id)
        setMembers((list) => list?.filter((x) => x.id !== ask.member.id) ?? null)
      }
      setAsk(null)
    } catch (e) {
      setAskError(isApiError(e) ? e.message : FAILED)
    } finally {
      setBusy(false)
    }
  }

  const enable = async (m: Member) => {
    try {
      put(await api.enable(m.id))
    } catch (e) {
      setLoadError(isApiError(e) ? e.message : FAILED)
    }
  }

  return (
    <div className="mx-auto max-w-[1100px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">الموظفين</h1>
          <p className="mt-1.5 text-sm text-muted">بيدخلوا برقم الموبايل. الباسورد المؤقت بيظهرلك مرة واحدة، وهما بيغيّروه أول ما يدخلوا.</p>
        </div>
        <Button fit onClick={() => setAdding(true)}>
          <Icon name="plus" />
          إضافة موظف
        </Button>
      </div>

      {loadError && <Alert className="mt-6">{loadError}</Alert>}
      {members === null && !loadError && <p className="py-16 text-center text-muted">بنجيب الفريق…</p>}
      {members && (
        <ul aria-label="الفريق" className="mt-6 flex flex-col gap-3">
          {members.map((m) => (
            <MemberRow
              key={m.id}
              member={m}
              onAsk={(kind) => (setAskError(null), setAsk({ kind, member: m }))}
              onEnable={() => void enable(m)}
            />
          ))}
        </ul>
      )}

      {adding && (
        <AddMember
          onClose={() => setAdding(false)}
          onAdded={(done) => {
            setMembers((list) => [...(list ?? []), done.member])
            setAdding(false)
            setShown({ password: done, isNew: true })
          }}
          add={api.add}
        />
      )}
      {shown && <PasswordShown {...shown} onClose={() => setShown(null)} />}
      {ask && (
        <ConfirmDialog
          title={TITLES[ask.kind](ask.member.full_name)}
          confirmLabel={CONFIRM[ask.kind]}
          busy={busy}
          error={askError}
          onConfirm={() => void act()}
          onCancel={() => setAsk(null)}
        >
          {DETAILS[ask.kind]}
        </ConfirmDialog>
      )}
    </div>
  )
}

const TITLES = {
  password: (name: string) => `باسورد جديد لـ ${name}؟`,
  disable: (name: string) => `توقف حساب ${name}؟`,
  delete: (name: string) => `تمسح حساب ${name}؟`,
}
const CONFIRM = { password: 'أيوه، اعمل باسورد جديد', disable: 'أيوه، أوقفه', delete: 'أيوه، امسحه' }
const DETAILS = {
  password: 'الباسورد القديم هيبطل، وهيخرج من كل الأجهزة. هتاخد باسورد مؤقت تسلّمهوله، ويغيّره أول ما يدخل.',
  disable: 'هيخرج من كل الأجهزة دلوقتي، ومش هيقدر يدخل لحد ما تفعّله تاني. كل اللي عمله يفضل زي ما هو.',
  delete: 'الحساب هيتمسح نهائي ومش هيرجع. اللي عمله قبل كده يفضل باسم "موظف محذوف"، ورقمه يقدر يتسجل تاني.',
}

function MemberRow({ member: m, onAsk, onEnable }: { member: Member; onAsk: (kind: 'password' | 'disable' | 'delete') => void; onEnable: () => void }) {
  const off = m.status === 'disabled'
  return (
    <li className={cx('flex flex-col gap-4 rounded-2xl border border-line bg-card p-4 sm:flex-row sm:items-center sm:p-5', off && 'opacity-70')}>
      <div className="flex min-w-0 flex-1 items-center gap-3.5">
        <span className="grid size-11 shrink-0 place-items-center rounded-full bg-bronze/12 text-[17px] font-semibold text-bronze">{m.full_name.trim().charAt(0)}</span>
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-2 font-semibold">
            {m.full_name}
            {m.is_me && <span className="rounded-md bg-cream/8 px-1.5 py-0.5 text-[11px] font-normal text-muted">انت</span>}
          </p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-muted">
            <bdi dir="ltr">{m.phone}</bdi>
            <span>{ROLE_AR[m.role]}</span>
            <span>{m.last_login_at ? `آخر دخول ${shortDate(m.last_login_at)}` : 'لسه مدخلش'}</span>
          </p>
        </div>
      </div>
      <span
        className={cx(
          'w-fit rounded-full px-2.5 py-1 text-[12px]',
          m.status === 'active' && 'bg-ok/12 text-ok',
          m.status === 'must_change' && 'bg-bronze/12 text-bronze',
          m.status === 'locked' && 'bg-warn/12 text-warn',
          off && 'bg-cream/8 text-muted',
        )}
      >
        {STATUS_AR[m.status]}
      </span>
      {!m.is_me && (
        <div className="flex flex-wrap gap-2">
          <Small onClick={() => onAsk('password')} icon="key">
            باسورد جديد
          </Small>
          {off ? (
            <Small onClick={onEnable} icon="check">
              تفعيل
            </Small>
          ) : (
            <Small onClick={() => onAsk('disable')} icon="close">
              إيقاف
            </Small>
          )}
          <Small onClick={() => onAsk('delete')} danger>
            مسح
          </Small>
        </div>
      )}
    </li>
  )
}

function Small({ onClick, icon, danger = false, children }: { onClick: () => void; icon?: 'key' | 'check' | 'close'; danger?: boolean; children: string }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cx(
        'flex h-9 cursor-pointer items-center gap-1.5 rounded-lg border px-3 text-[13px] transition',
        danger ? 'border-late/35 text-late hover:bg-late/10' : 'border-line-strong text-soft hover:bg-cream/6 hover:text-cream',
      )}
    >
      {icon && <Icon name={icon} size={14} />}
      {children}
    </button>
  )
}

function AddMember({ onClose, onAdded, add }: { onClose: () => void; onAdded: (done: TemporaryPassword) => void; add: (input: TeamMemberBody) => Promise<TemporaryPassword> }) {
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<TeamMemberForm, unknown, TeamMemberBody>({
    resolver: zodResolver(teamMemberSchema),
    defaultValues: { full_name: '', phone: '', role: 'staff' },
  })
  const submit = handleSubmit(async (body) => {
    try {
      onAdded(await add(body))
    } catch (error) {
      if (isApiError(error, 'phone_taken')) setError('phone', { message: error.message })
      else showApiError(error, setError, ['full_name', 'phone'])
    }
  })
  return (
    <Modal title="إضافة موظف" busy={isSubmitting} onClose={onClose}>
      <form noValidate onSubmit={submit} className="mt-5 flex flex-col gap-4.5">
        {errors.root && <Alert>{errors.root.message}</Alert>}
        <Field label="الاسم" autoComplete="off" error={errors.full_name?.message} {...register('full_name')} />
        <Field label="رقم الموبايل (بيدخل بيه)" type="tel" inputMode="tel" ltr autoComplete="off" placeholder="010 1234 5678" error={errors.phone?.message} {...register('phone')} />
        <fieldset>
          <legend className="mb-2 text-sm font-medium text-soft">الدور</legend>
          <div className="grid grid-cols-2 gap-2.5">
            {(['staff', 'admin'] as const).map((role) => (
              <label key={role} className="flex cursor-pointer items-center gap-2.5 rounded-xl border border-line-strong px-3.5 py-3 text-sm has-checked:border-bronze/60 has-checked:bg-bronze/8">
                <input type="radio" value={role} className="accent-bronze" {...register('role')} />
                {ROLE_AR[role]}
              </label>
            ))}
          </div>
        </fieldset>
        <p className="text-[13px] leading-6 text-muted">الباسورد بيتعمل تلقائي، وهيظهرلك بعد الإضافة علشان تسلّمه.</p>
        <div className="flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button fit variant="secondary" onClick={onClose} disabled={isSubmitting}>
            رجوع
          </Button>
          <Button fit type="submit" loading={isSubmitting}>
            أضف
          </Button>
        </div>
      </form>
    </Modal>
  )
}

/** The temporary password, once: big, easy to read out, one button to copy. Closing it is final. */
function PasswordShown({ password: { member, temporary_password }, isNew, onClose }: { password: TemporaryPassword; isNew: boolean; onClose: () => void }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(temporary_password)
      setCopied(true)
    } catch {
      setCopied(false) // no clipboard (an old browser): they read it off the screen
    }
  }
  return (
    <Modal title={isNew ? `اتضاف ${member.full_name}` : `باسورد جديد لـ ${member.full_name}`} onClose={onClose}>
      <p className="mt-2.5 text-[14.5px] leading-7 text-soft">
        سلّمه الباسورد ده. هيدخل برقمه <bdi dir="ltr">{member.phone}</bdi>، وأول ما يدخل هيختار باسورد جديد.
      </p>
      <div className="mt-5 flex items-center justify-between gap-3 rounded-2xl border border-bronze/35 bg-bronze/8 px-4 py-3.5">
        <code dir="ltr" aria-label="الباسورد المؤقت" className="font-mono text-[22px] tracking-[0.12em] text-cream select-all">
          {temporary_password}
        </code>
        <button type="button" onClick={() => void copy()} className="flex h-9 shrink-0 cursor-pointer items-center gap-1.5 rounded-lg border border-line-strong px-3 text-[13px] hover:bg-cream/6">
          <Icon name={copied ? 'check' : 'share'} size={14} />
          {copied ? 'اتنسخ' : 'انسخ'}
        </button>
      </div>
      <Alert tone="info" className="mt-4">
        الباسورد ده مش هيظهر تاني. لو ضاع، اعمله باسورد جديد.
      </Alert>
      <div className="mt-6 flex justify-end">
        <Button fit onClick={onClose}>
          تمام، سلّمته
        </Button>
      </div>
    </Modal>
  )
}
