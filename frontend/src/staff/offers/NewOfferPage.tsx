// "عرض جديد": the kind (each has its own fixed email — nothing typed here goes in it except the units, the numbers
// and the dates), a title for the team, the units, the discount and its last day (خصم لفترة) or the plan (نظام
// سداد), and who gets it. Beside it, live: the email exactly as it will arrive, and below, everyone it will go to by
// name — those sent an offer in the last 3 days are marked, and anyone can be taken off with one click. A staff
// member sends it to the admins; an admin sees the whole review once more and sends it with "أكّد وابعت".
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, offersApi, unitsDeskApi, type DeskUnitRow, type OfferAudience, type OfferDraft, type OfferKind, type OfferReview } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'
import { cairo } from '../reminders/time'
import { useStaffSession } from '../useStaffSession'
import { announceOffers } from './events'

const KINDS: { key: OfferKind; label: string }[] = [
  { key: 'discount', label: 'خصم لفترة' },
  { key: 'new_units', label: 'وحدات جديدة' },
  { key: 'price_drop', label: 'السعر نزل' },
  { key: 'payment_plan', label: 'نظام سداد' },
]
const AUDIENCES: { key: OfferAudience; label: string }[] = [
  { key: 'all', label: 'كل العملاء الموافقين على الرسايل' },
  { key: 'favorites', label: 'اللي حافظين الوحدات دي بس' },
  { key: 'matching', label: 'اللي بيدوّروا على نفس النوع والميزانية' },
]
const BOX = 'mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60'

export function NewOfferPage() {
  const { auth, me } = useStaffSession()
  const admin = me?.role === 'admin'
  const api = useMemo(() => offersApi(auth.client), [auth.client])
  const units = useMemo(() => unitsDeskApi(auth.client), [auth.client])
  const navigate = useNavigate()
  const today = cairo().day
  const [kind, setKind] = useState<OfferKind>('discount')
  const [title, setTitle] = useState('')
  const [codes, setCodes] = useState<string[]>([])
  const [pct, setPct] = useState('')
  const [endsOn, setEndsOn] = useState('')
  const [plan, setPlan] = useState('')
  const [plans, setPlans] = useState<{ value: string; label: string }[]>([])
  const [audience, setAudience] = useState<OfferAudience>('all')
  const [removed, setRemoved] = useState<Set<string>>(new Set())
  const [q, setQ] = useState('')
  const [found, setFound] = useState<DeskUnitRow[]>([])
  const [review, setReview] = useState<OfferReview | null>(null)
  const [reviewing, setReviewing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.plans().then(setPlans).catch(() => {})
  }, [api])
  useEffect(() => {
    if (q.trim().length < 2) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      units
        .search({ q, status: 'available' }, ctrl.signal)
        .then((p) => setFound(p.rows.filter((r) => r.listed && !codes.includes(r.code)).slice(0, 8)))
        .catch(() => {})
    }, 250)
    return () => (clearTimeout(timer), ctrl.abort())
  }, [units, q, codes])

  const draft = (): OfferDraft | null => {
    if (!codes.length) return null
    if (kind === 'discount' && (!(Number(pct) > 0) || !endsOn)) return null
    if (kind === 'payment_plan' && !plan) return null
    return {
      kind,
      title: title.trim().length >= 3 ? title.trim() : 'عرض جديد',
      unit_codes: codes,
      discount_pct: kind === 'discount' ? pct : null,
      plan_code: kind === 'payment_plan' ? plan : null,
      ends_on: endsOn || null,
      audience,
      removed: [...removed],
    }
  }
  const key = JSON.stringify(draft())
  useEffect(() => {
    const d = draft()
    if (!d) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      api
        .preview(d, ctrl.signal)
        .then((r) => (setReview(r), setError(null)))
        .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجهز المراجعة.'))
    }, 400)
    return () => (clearTimeout(timer), ctrl.abort())
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` is the draft itself
  }, [api, key])

  const missing = [
    ...(title.trim().length < 3 ? ['اسم العرض'] : []),
    ...(!codes.length ? ['الوحدات'] : []),
    ...(kind === 'discount' && !(Number(pct) > 0) ? ['نسبة الخصم'] : []),
    ...((kind === 'discount' && !endsOn) ? ['ميعاد النهاية'] : []),
    ...(kind === 'payment_plan' && !plan ? ['نظام السداد'] : []),
  ]
  const shown = review && draft() ? review : null
  const blocked = missing.length > 0 || !shown || shown.problems.length > 0 || shown.counts.all === 0

  const send = async () => {
    const d = draft()
    if (!d || blocked) return
    setBusy(true)
    setError(null)
    try {
      const out = await api.submit({ ...d, title: title.trim(), confirmed: admin })
      announceOffers()
      navigate(`/offers?${out.status === 'pending' ? 'tab=pending&' : ''}code=${out.code}`, { replace: true })
    } catch (e) {
      setReviewing(false)
      setError(isApiError(e) ? e.message : 'مقدرناش نبعت العرض. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const toggle = (id: string) => {
    const next = new Set(removed)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setRemoved(next)
  }

  return (
    <div className="mx-auto max-w-[1300px]">
      <Link to="/offers" className="inline-flex items-center gap-1 text-sm text-muted hover:text-cream">
        <Icon name="chevronStart" size={15} />
        العروض
      </Link>
      <h1 className="mt-3 font-kufi text-[28px] font-bold">عرض جديد</h1>
      {error && <Alert className="mt-4">{error}</Alert>}

      <div className="mt-6 grid gap-5 lg:grid-cols-[minmax(0,1fr)_440px]">
        <div className="flex flex-col gap-5">
          <section aria-label="العرض" className="flex flex-col gap-4 rounded-2xl border border-line bg-card p-5">
            <div>
              <p className="text-[12.5px] text-muted">نوع العرض</p>
              <div className="mt-1.5 flex flex-wrap gap-2">
                {KINDS.map((k) => (
                  <button key={k.key} type="button" aria-pressed={k.key === kind} onClick={() => setKind(k.key)} className={cx('h-9 cursor-pointer rounded-lg border px-3 text-sm', k.key === kind ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
                    {k.label}
                  </button>
                ))}
              </div>
            </div>
            <label htmlFor="offer-title" className="text-[12.5px] text-muted">
              اسم العرض <span className="text-faint">(للفريق بس، مش بيظهر للعميل)</span>
              <input id="offer-title" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} placeholder="خصم شقق عمارة A" className={BOX} />
            </label>
            <div>
              <p className="text-[12.5px] text-muted">الوحدات</p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {codes.map((c) => (
                  <button key={c} type="button" aria-label={`شيل ${c}`} onClick={() => setCodes(codes.filter((x) => x !== c))} className="cursor-pointer rounded-md bg-cream/6 px-2 py-1 text-[13px] hover:bg-late/15" dir="ltr">
                    {c} ×
                  </button>
                ))}
              </div>
              <div className="relative mt-2">
                <label htmlFor="offer-unit" className="sr-only">
                  ضيف وحدة
                </label>
                <input id="offer-unit" dir="ltr" value={q} onChange={(e) => setQ(e.target.value)} placeholder="ضيف وحدة: A-0" className={cx(BOX, 'mt-0 text-end uppercase')} />
                {q.trim().length >= 2 && found.length > 0 && (
                  <ul className="absolute inset-x-0 top-11 z-10 overflow-hidden rounded-xl border border-line-strong bg-card shadow-lg">
                    {found.map((u) => (
                      <li key={u.code}>
                        <button type="button" onClick={() => (setCodes([...codes, u.code]), setQ(''), setFound([]))} className="flex w-full cursor-pointer justify-between px-3 py-2 text-sm hover:bg-cream/5">
                          <bdi dir="ltr" className="font-semibold">
                            {u.code}
                          </bdi>
                          <span className="text-muted">
                            {u.type_ar} · {u.price_ar}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </div>
            {kind === 'discount' && (
              <div className="grid grid-cols-2 gap-3">
                <label htmlFor="offer-pct" className="text-[12.5px] text-muted">
                  نسبة الخصم %
                  <input id="offer-pct" dir="ltr" inputMode="decimal" value={pct} onChange={(e) => setPct(e.target.value.replace(/[^\d.]/g, ''))} placeholder="5" className={cx(BOX, 'text-end')} />
                </label>
                <label htmlFor="offer-ends" className="text-[12.5px] text-muted">
                  لحد
                  <input id="offer-ends" type="date" min={today} value={endsOn} onChange={(e) => setEndsOn(e.target.value)} className={BOX} />
                </label>
              </div>
            )}
            {kind === 'payment_plan' && (
              <label htmlFor="offer-plan" className="text-[12.5px] text-muted">
                نظام السداد
                <select id="offer-plan" value={plan} onChange={(e) => setPlan(e.target.value)} className={BOX}>
                  <option value="" disabled>
                    اختار
                  </option>
                  {plans.map((p) => (
                    <option key={p.value} value={p.value}>
                      {p.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <fieldset>
              <legend className="text-[12.5px] text-muted">مين يوصله</legend>
              <div className="mt-1.5 flex flex-col gap-2">
                {AUDIENCES.map((a) => (
                  <button key={a.key} type="button" aria-pressed={a.key === audience} onClick={() => (setAudience(a.key), setRemoved(new Set()))} className={cx('flex cursor-pointer items-center justify-between rounded-xl border px-3 py-2.5 text-sm', a.key === audience ? 'border-bronze/50 bg-bronze/8' : 'border-line-strong hover:bg-cream/4')}>
                    <span>{a.label}</span>
                    {shown && <span className="text-muted">{shown.audience_sizes[a.key]} عميل</span>}
                  </button>
                ))}
              </div>
            </fieldset>
          </section>

          {shown && (
            <section aria-label="هيوصل لمين" className="rounded-2xl border border-line bg-card p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="font-semibold">هيوصل لـ {shown.counts.all} عميل</h2>
                <p className="text-[12.5px] text-muted">
                  {shown.counts.email} إيميل دلوقتي · {shown.counts.waiting} مستنيين واتساب/SMS{shown.counts.removed ? ` · شلت ${shown.counts.removed}` : ''}
                </p>
              </div>
              {shown.counts.recent > 0 && <p className="mt-2 rounded-lg bg-warn/8 px-3 py-2 text-[13px] text-warn">{shown.counts.recent === 1 ? 'عميل واحد' : `${shown.counts.recent} عملاء`} اتبعتلهم عرض في آخر 3 أيام. تقدر تشيلهم أو تسيبهم.</p>}
              <ul className="mt-3 max-h-[360px] divide-y divide-line overflow-y-auto rounded-xl border border-line">
                {shown.recipients.map((r) => (
                  <li key={r.id} className={cx('flex items-center justify-between gap-3 px-3 py-2 text-sm', r.removed && 'opacity-50')}>
                    <span>
                      <span className={cx(r.removed && 'line-through')}>{r.name}</span>
                      <span className="ms-2 text-[12px] text-faint">{r.channel_ar}</span>
                      {r.recent_ar && <span className="ms-2 rounded bg-warn/12 px-1.5 text-[11.5px] text-warn">{r.recent_ar}</span>}
                    </span>
                    <button type="button" onClick={() => toggle(r.id)} className="cursor-pointer text-[12.5px] text-faint hover:text-cream">
                      {r.removed ? 'رجّعه' : 'شيل'}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <section className="rounded-2xl border border-line bg-card p-5">
            {missing.length > 0 && (
              <p className="text-sm text-muted">
                <span className="text-soft">ناقص:</span> {missing.join('، ')}
              </p>
            )}
            {shown?.problems.map((p) => (
              <p key={p} className="text-sm text-late-text">
                {p}
              </p>
            ))}
            {shown?.warnings.map((w) => (
              <p key={w} className="text-sm text-warn">
                {w}
              </p>
            ))}
            <Button className="mt-3" loading={busy && !reviewing} disabled={blocked} onClick={() => (admin ? setReviewing(true) : void send())}>
              {admin ? 'راجع قبل ما تبعت' : 'ابعته للأدمن'}
            </Button>
          </section>
        </div>

        <aside aria-label="الإيميل" className="h-fit rounded-2xl border border-line bg-card p-5 lg:sticky lg:top-4">
          <p className="text-[12.5px] text-muted">الإيميل زي ما هيوصل (قالب ثابت، من غير أي كتابة حرة)</p>
          {shown ? (
            <>
              <p className="mt-2 text-sm">
                <span className="text-faint">العنوان:</span> {shown.email_subject}
              </p>
              <iframe title="شكل الإيميل" srcDoc={shown.email_html} sandbox="" className="mt-3 h-[640px] w-full rounded-xl border border-line bg-ink" />
            </>
          ) : (
            <p className="mt-6 rounded-xl border border-dashed border-line-strong px-4 py-16 text-center text-sm text-muted">اختار الوحدات والتفاصيل وهيظهر هنا.</p>
          )}
        </aside>
      </div>

      {reviewing && shown && (
        <Modal title="راجع قبل ما تبعت" busy={busy} wide onClose={() => setReviewing(false)}>
          <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5 text-sm sm:grid-cols-3">
            {[
              ['النوع', shown.kind_ar],
              ['الاسم', title.trim()],
              ['الخصم', shown.discount_ar ?? '—'],
              ['يبدأ', shown.starts_ar],
              ['لحد', shown.ends_ar ?? '—'],
              ['الوحدات', String(shown.lines.length)],
              ['هيوصل لـ', `${shown.counts.all} عميل (${shown.counts.email} إيميل دلوقتي)`],
              ['اتبعتلهم من 3 أيام', String(shown.counts.recent)],
              ['مين', shown.audience_ar],
            ].map(([k, v]) => (
              <div key={k}>
                <dt className="text-[12px] text-faint">{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <ul className="mt-4 flex flex-wrap gap-2 text-[13px]">
            {shown.lines.map((l) => (
              <li key={l.code} className="rounded-lg bg-cream/5 px-2.5 py-1.5">
                <bdi dir="ltr" className="font-semibold">
                  {l.code}
                </bdi>{' '}
                {l.offer_price_ar ? (
                  <>
                    <span className="text-muted line-through">{l.price_ar}</span> <span className="text-bronze">{l.offer_price_ar}</span>
                  </>
                ) : (
                  <span className="text-muted">{l.price_ar}</span>
                )}
              </li>
            ))}
          </ul>
          {shown.warnings.map((w) => (
            <p key={w} className="mt-3 text-sm text-warn">
              {w}
            </p>
          ))}
          <div className="mt-5 flex flex-wrap gap-3">
            <Button fit loading={busy} onClick={() => void send()}>
              أكّد وابعت
            </Button>
            <Button fit variant="secondary" disabled={busy} onClick={() => setReviewing(false)}>
              ارجع عدّل
            </Button>
          </div>
        </Modal>
      )}
    </div>
  )
}
