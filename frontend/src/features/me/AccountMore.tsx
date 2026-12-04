// The rest of بياناتي: the devices signed in with the account, the marketing emails, and asking for the data to be
// deleted. (The page and its first cards are AccountPage.tsx.)
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { useSession } from '@/app/useSession'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { isApiError, meApi, type Customer, type Deletion, type Device } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Card } from './Card'
import { deviceName, shortDate } from './devices'

export function DevicesCard() {
  const { auth } = useSession()
  const [devices, setDevices] = useState<Device[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    auth
      .devices()
      .then((list) => live && setDevices(list))
      .catch((e: unknown) => live && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الأجهزة.'))
    return () => {
      live = false
    }
  }, [auth, attempt])

  const logoutOthers = async () => {
    setBusy(true)
    try {
      const { ended } = await auth.logoutOthers()
      setNotice(ended > 0 ? `خرّجنا ${ended === 1 ? 'جهاز' : `${ended} أجهزة`}.` : 'مفيش أجهزة تانية.')
      setAsking(false)
      setAttempt((n) => n + 1)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نخرّج الأجهزة. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  const others = devices?.filter((d) => !d.current).length ?? 0
  return (
    <Card id="devices-title" title="الأجهزة" note="الأجهزة الداخلة بحسابك دلوقتي. لو فيه جهاز مش بتاعك، خرّجه وغيّر الباسورد.">
      {notice && (
        <Alert tone="info" className="mb-4">
          {notice}
        </Alert>
      )}
      {error && <Alert className="mb-4">{error}</Alert>}
      {devices === null && !error && <p className="text-sm text-muted">بنجيب الأجهزة…</p>}
      {devices && (
        <ul className="flex flex-col gap-2.5">
          {devices.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3.5 py-2.5">
              <div className="min-w-0">
                <p className="truncate text-sm font-medium text-cream">{deviceName(d.user_agent)}</p>
                <p className="mt-0.5 text-[12px] text-faint">آخر استخدام {shortDate(d.last_used_at)}</p>
              </div>
              {d.current && <span className="shrink-0 rounded-md bg-bronze/15 px-2 py-0.5 text-[11.5px] text-bronze">الجهاز ده</span>}
            </li>
          ))}
        </ul>
      )}
      {others > 0 && (
        <Button fit variant="danger" className="mt-4" onClick={() => (setNotice(null), setAsking(true))}>
          اخرج من كل الأجهزة التانية
        </Button>
      )}
      {asking && (
        <ConfirmDialog
          title="تخرّج الأجهزة التانية؟"
          confirmLabel="أيوه، خرّجهم"
          busy={busy}
          error={null}
          onConfirm={() => void logoutOthers()}
          onCancel={() => setAsking(false)}
        >
          هنخرّج {others === 1 ? 'جهاز واحد' : `${others} أجهزة`}، والجهاز ده يفضل داخل.
        </ConfirmDialog>
      )}
    </Card>
  )
}

type Marketing = Pick<Customer, 'marketing_email' | 'marketing_whatsapp'>

export function MarketingCard({ customer, onSaved }: { customer: Customer; onSaved: (m: Marketing) => void }) {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [on, setOn] = useState(customer.marketing_email)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const flip = useCallback(async () => {
    const next = !on
    setOn(next) // at once; put back if the API refuses
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.setMarketingEmail(next))
    } catch (e) {
      setOn(!next)
      setError(isApiError(e) ? e.message : 'مقدرناش نحفظ. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }, [api, on, onSaved])

  return (
    <Card id="marketing-title" title="الرسايل التسويقية" note="العروض والوحدات الجديدة. تنبيهات حجوزاتك بتوصلك في كل الأحوال.">
      {error && <Alert className="mb-4">{error}</Alert>}
      <div className="flex flex-col gap-3">
        <Switch label="على الإيميل" on={on} disabled={busy} onClick={() => void flip()} />
        <Switch label="على الواتساب" on={customer.marketing_whatsapp} disabled soon />
      </div>
    </Card>
  )
}

function Switch({ label, on, disabled, soon = false, onClick }: { label: string; on: boolean; disabled?: boolean; soon?: boolean; onClick?: () => void }) {
  return (
    <div className="flex items-center justify-between gap-3 rounded-xl border border-line px-3.5 py-3">
      <span className="text-sm text-cream">
        {label}
        {soon && <span className="ms-2 rounded-md bg-bronze/15 px-1.5 py-0.5 text-[11px] text-bronze">قريبًا</span>}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={`${label}${soon ? ' (قريبًا)' : ''}`}
        disabled={disabled}
        onClick={onClick}
        className={cx(
          'relative h-7 w-12 shrink-0 cursor-pointer rounded-full border transition disabled:cursor-not-allowed',
          on ? 'border-bronze/60 bg-bronze/70' : 'border-line-strong bg-surface',
          soon && 'opacity-50',
        )}
      >
        <span className={cx('absolute top-0.5 size-[22px] rounded-full bg-cream shadow transition-all', on ? 'start-[22px]' : 'start-0.5')} />
      </button>
    </div>
  )
}

export function DeletionCard({ deletion: initial }: { deletion: Deletion | null }) {
  const { auth } = useSession()
  const api = useMemo(() => meApi(auth.client), [auth.client])
  const [deletion, setDeletion] = useState(initial)
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const request = async () => {
    setBusy(true)
    setError(null)
    try {
      setDeletion(await api.requestDeletion())
      setAsking(false)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نبعت الطلب. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card id="deletion-title" title="مسح بياناتي" note="القسم المختص بيمسح بياناتك وحسابك، وممكن يتواصل معاك الأول يتأكد إنه انت.">
      {deletion ? (
        <div role="status" className="rounded-xl border border-warn/35 bg-warn/8 p-3.5 text-sm leading-7 text-soft">
          طلبك مفتوح <bdi dir="ltr" className="text-cream">({deletion.code})</bdi>. {deletion.due_ar}، وبياناتك هتتمسح خلال {deletion.days} يوم.{' '}
          <Link to="/me/requests" className="text-bronze underline-offset-4 hover:underline">
            طلباتي
          </Link>
        </div>
      ) : (
        <Button fit variant="danger" onClick={() => setAsking(true)}>
          اطلب مسح بياناتي
        </Button>
      )}
      {asking && (
        <ConfirmDialog
          title="تطلب مسح بياناتك؟"
          confirmLabel="أيوه، ابعت الطلب"
          busy={busy}
          error={error}
          onConfirm={() => void request()}
          onCancel={() => setAsking(false)}
        >
          هنبعت طلب للقسم المختص يمسح حسابك وبياناتك كلها: محادثاتك مع دليل، وحجوزاتك، والمفضلة. المسح مش بيحصل في نفس
          اللحظة، وتقدر تلغي الطلب من طلباتي لحد ما حد يستلمه.
        </ConfirmDialog>
      )}
    </Card>
  )
}
