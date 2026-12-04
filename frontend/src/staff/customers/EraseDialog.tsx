// "امسح بيانات العميل" (admins only): what goes and what stays as "عميل محذوف", the upcoming viewings that will be
// cancelled and the requests that will be closed, the fixed email, then the customer's mobile (or email) typed to
// confirm. Erasing can't be undone.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { customersApi, isApiError, type ErasePreview } from '@/lib/api'

import { Modal } from '../Modal'
import { useStaffSession } from '../useStaffSession'

const digits = (s: string) => s.replace(/\D/g, '')

/** Input: the customer; `onDone` after the erase (the page leaves: the customer no longer exists). */
export function EraseDialog({ customerId, onClose, onDone }: { customerId: string; onClose: () => void; onDone: () => void }) {
  const { auth } = useStaffSession()
  const api = useMemo(() => customersApi(auth.client), [auth.client])
  const [p, setP] = useState<ErasePreview | null>(null)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api
      .erasePreview(customerId)
      .then(setP)
      .catch((e: unknown) => setError(isApiError(e) ? e.message : 'مقدرناش نجيب بيانات العميل.'))
  }, [api, customerId])

  const matches = !!p && (p.confirm_with === 'phone' ? digits(typed) !== '' && digits(typed) === digits(p.phone ?? '') : typed.trim().toLowerCase() === (p.email ?? '').toLowerCase())
  const erase = async () => {
    if (!matches) return
    setBusy(true)
    setError(null)
    try {
      await api.erase(customerId, typed)
      onDone()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نمسح دلوقتي. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={p ? `امسح بيانات ${p.full_name}` : 'امسح بيانات العميل'} busy={busy} wide onClose={onClose}>
      {!p && !error && <p className="mt-4 text-sm text-muted">بنجيب البيانات…</p>}
      {p && (
        <div className="mt-3 flex flex-col gap-4">
          <p className="text-sm text-soft">
            {p.request_code ? (
              <>
                العميل طلب يمسح بياناته (<bdi dir="ltr">{p.request_code}</bdi>).{' '}
              </>
            ) : null}
            المسح نهائي ومينفعش يرجع.
          </p>
          <div className="grid gap-3 text-[13px] md:grid-cols-2">
            <section aria-label="هيتمسح" className="rounded-xl bg-late/8 p-4">
              <p className="font-semibold text-late-text">هيتمسح</p>
              <ul className="mt-2 flex list-disc flex-col gap-1 ps-4 text-soft">
                <li>الاسم والموبايل والإيميل والباسورد</li>
                <li>محادثاته مع دليل{p.chats ? ` (${p.chats})` : ''} وذاكرة المحادثة</li>
                <li>المفضلة{p.favorites ? ` (${p.favorites})` : ''} وتفضيلاته وسجل تصفحه</li>
                <li>أجهزته وجلساته (بيخرج من كل حتة)</li>
                <li>ملاحظات الفريق عليه وتذكيراته المفتوحة</li>
              </ul>
            </section>
            <section aria-label="هيفضل" className="rounded-xl bg-cream/4 p-4">
              <p className="font-semibold">هيفضل من غير اسم</p>
              <ul className="mt-2 flex list-disc flex-col gap-1 ps-4 text-soft">
                <li>عدد الطلبات والمعاينات ونتايجها، باسم "عميل محذوف"، علشان أرقام أداء الفريق</li>
                <li>سجل مين مسح وامتى</li>
              </ul>
            </section>
          </div>
          {(p.viewings.length > 0 || p.open_requests > 0) && (
            <div className="rounded-xl border border-warn/40 bg-warn/8 px-4 py-3 text-[13px] text-soft">
              {p.viewings.map((v) => (
                <p key={v.when_ar + v.unit_code}>
                  عنده معاينة {v.when_ar}
                  {v.unit_code && (
                    <>
                      {' '}
                      على <bdi dir="ltr">{v.unit_code}</bdi>
                    </>
                  )}
                  ، هتتلغي.
                </p>
              ))}
              {p.open_requests > 0 && <p>{p.open_requests === 1 ? 'عنده طلب مفتوح هيتقفل.' : `عنده ${p.open_requests} طلبات مفتوحة هيتقفلوا.`}</p>}
            </div>
          )}
          <p className="text-[13px] text-soft">{p.email_goes ? 'هيوصله إيميل ثابت: "اتمسحت بياناتك من دليل بناءً على طلبك".' : 'مفيش إيميل متأكد عنده، فمش هيوصله إيميل.'}</p>
          <label className="text-[12.5px] text-muted">
            {p.confirm_with === 'phone' ? 'اكتب رقم موبايل العميل علشان تأكد' : 'اكتب إيميل العميل علشان تأكد'}
            <span className="ms-1 text-faint">
              (<bdi dir="ltr">{p.confirm_with === 'phone' ? p.phone : p.email}</bdi>)
            </span>
            <input value={typed} dir="ltr" autoComplete="off" onChange={(e) => setTyped(e.target.value)} className="mt-1.5 h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-late/60" />
          </label>
          {error && <Alert>{error}</Alert>}
          <Button variant="danger" loading={busy} disabled={!matches} onClick={() => void erase()}>
            امسح نهائي
          </Button>
        </div>
      )}
      {!p && error && <Alert className="mt-4">{error}</Alert>}
    </Modal>
  )
}
