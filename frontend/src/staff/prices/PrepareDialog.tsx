// Preparing a price change for the units chosen on the board, in two steps. First the change: "بنسبة" (+5 / -3, to
// the nearest 1,000) or "سعر لكل وحدة" (two forms, one is picked) — or "جدّد" (the same price, a new validity) — with
// the start day, the validity and the reason. Then the full review from the API (the very numbers that will go
// live): a staff member sends it to the admins; an admin publishes it with "أكّد ونزّل", like the last step of a job
// application.
import { useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, type PriceBoardRow, type PriceDraft, type PriceOfferChoice, type PriceRequest, type PriceReview, type PricesApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'
import { cairo } from '../reminders/time'
import { LinesTable } from './ReviewTable'
import { ValidityField } from './ValidityField'

type Props = { units: PriceBoardRow[]; renew: boolean; admin: boolean; api: PricesApi; onClose: () => void; onDone: (r: PriceRequest) => void }
const MIN_REASON = 3

export function PrepareDialog({ units, renew, admin, api, onClose, onDone }: Props) {
  const today = cairo().day
  const [method, setMethod] = useState<'percent' | 'fixed'>('percent')
  const [percent, setPercent] = useState('')
  const [prices, setPrices] = useState<Record<string, string>>(() => Object.fromEntries(units.map((u) => [u.code, u.price ? String(u.price) : ''])))
  const [startsOn, setStartsOn] = useState(today)
  const [until, setUntil] = useState<string | null>(null)
  const [reason, setReason] = useState(renew ? 'تجديد صلاحية السعر' : '')
  const [review, setReview] = useState<PriceReview | null>(null)
  const [offers, setOffers] = useState<Record<string, PriceOfferChoice>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const draft = (): PriceDraft => {
    const base = { starts_on: startsOn === today ? null : startsOn, valid_until: until || null, reason: reason.trim(), ...(Object.keys(offers).length ? { offers } : {}) }
    if (renew) return { ...base, method: 'renew', unit_codes: units.map((u) => u.code) }
    if (method === 'percent') return { ...base, method: 'percent', unit_codes: units.map((u) => u.code), percent: percent.trim() }
    return { ...base, method: 'fixed', prices: Object.fromEntries(units.map((u) => [u.code, Number((prices[u.code] ?? '').replace(/[^\d]/g, ''))])) }
  }
  const ready =
    reason.trim().length >= MIN_REASON &&
    until !== '' &&
    (renew || (method === 'percent' ? Number(percent) !== 0 && !Number.isNaN(Number(percent)) : units.every((u) => Number((prices[u.code] ?? '').replace(/[^\d]/g, '')) > 0)))

  const run = async (step: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await step()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نكمل دلوقتي. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const title = renew ? `تجديد سعر ${units.length === 1 ? units[0]!.code : `${units.length} وحدات`}` : `تعديل سعر ${units.length === 1 ? units[0]!.code : `${units.length} وحدات`}`

  if (review) {
    return (
      <Modal title={admin ? 'راجع قبل ما تنزّل' : 'راجع قبل ما تبعت'} busy={busy} wide onClose={onClose}>
        <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-4">
          {[
            ['الطريقة', review.method_ar],
            ['يبدأ', review.starts_ar],
            ['الصلاحية', review.validity_ar],
            ['هيتطبق', review.goes_live_now ? 'على طول بعد التأكيد' : 'لما أدمن يوافق'],
          ].map(([k, v]) => (
            <div key={k}>
              <dt className="text-[12px] text-faint">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-3 rounded-xl bg-cream/4 px-3.5 py-2.5 text-sm">
          <span className="text-muted">السبب:</span> {review.reason}
        </p>
        <div className="mt-3">
          <LinesTable lines={review.lines} />
        </div>
        {review.lines
          .filter((l) => l.offer)
          .map((l) => (
            <OfferChoiceRow
              key={l.code}
              code={l.code}
              offer={l.offer!}
              value={offers[l.code]}
              busy={busy}
              onChange={(choice) => {
                const next = { ...offers, [l.code]: choice }
                setOffers(next)
                void run(async () => setReview(await api.preview({ ...draft(), offers: next })))
              }}
            />
          ))}
        {review.problems.length > 0 && (
          <Alert className="mt-3">
            {review.problems.map((p) => (
              <span key={p} className="block">
                {p}
              </span>
            ))}
          </Alert>
        )}
        {error && <Alert className="mt-3">{error}</Alert>}
        <div className="mt-5 flex flex-wrap gap-3">
          <Button fit loading={busy} disabled={review.problems.length > 0} onClick={() => void run(async () => onDone(await api.submit({ ...draft(), confirmed: admin })))}>
            {admin ? 'أكّد ونزّل' : 'ابعته للأدمن'}
          </Button>
          <Button fit variant="secondary" disabled={busy} onClick={() => setReview(null)}>
            ارجع عدّل
          </Button>
        </div>
      </Modal>
    )
  }

  return (
    <Modal title={title} busy={busy} wide={!renew && method === 'fixed'} onClose={onClose}>
      {!renew && (
        <div role="tablist" aria-label="طريقة التعديل" className="mt-4 flex gap-2 text-sm">
          {(
            [
              ['percent', 'زوّد / قلّل بنسبة'],
              ['fixed', 'سعر لكل وحدة'],
            ] as const
          ).map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={method === k} onClick={() => setMethod(k)} className={cx('h-9 cursor-pointer rounded-lg border px-3', method === k ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
              {label}
            </button>
          ))}
        </div>
      )}
      {renew && <p className="mt-2 text-sm text-muted">نفس السعر، صلاحية جديدة. {units.map((u) => u.code).join('، ')}</p>}

      <div className="mt-4 flex flex-col gap-4">
        {!renew && method === 'percent' && (
          <label htmlFor="price-percent" className="text-[12.5px] text-muted">
            النسبة % <span className="text-faint">(سالب للتخفيض: -3)</span>
            <input id="price-percent" dir="ltr" inputMode="decimal" value={percent} onChange={(e) => setPercent(e.target.value.replace(/[^\d.-]/g, ''))} placeholder="5" className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-end text-sm text-cream outline-none focus:border-bronze/60" />
          </label>
        )}
        {!renew && method === 'fixed' && (
          <ul className="flex max-h-[40dvh] flex-col gap-2 overflow-y-auto">
            {units.map((u) => (
              <li key={u.code} className="flex items-center gap-3">
                <label htmlFor={`price-${u.code}`} className="w-24 shrink-0 text-sm font-semibold">
                  <bdi dir="ltr">{u.code}</bdi>
                </label>
                <span className="w-28 shrink-0 text-[12.5px] text-muted">{u.price_ar}</span>
                <input id={`price-${u.code}`} dir="ltr" inputMode="numeric" value={prices[u.code] ?? ''} onChange={(e) => setPrices({ ...prices, [u.code]: e.target.value.replace(/[^\d,]/g, '') })} className="h-10 min-w-0 flex-1 rounded-xl border border-line-strong bg-ink/40 px-3 text-end text-sm outline-none focus:border-bronze/60" />
              </li>
            ))}
          </ul>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <label htmlFor="price-starts" className="text-[12.5px] text-muted">
            يبدأ من
            <input id="price-starts" type="date" min={today} value={startsOn} onChange={(e) => setStartsOn(e.target.value || today)} className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60" />
          </label>
          <ValidityField until={until} min={startsOn} onChange={setUntil} />
        </div>
        <label htmlFor="price-reason" className="text-[12.5px] text-muted">
          السبب <span className="text-faint">(بيفضل جوه الفريق)</span>
          <textarea id="price-reason" rows={2} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="مثلًا: زيادة أسعار الحديد" className="mt-1.5 w-full resize-none rounded-xl border border-line-strong bg-ink/40 px-3.5 py-2.5 text-sm text-cream outline-none focus:border-bronze/60" />
        </label>
      </div>
      {error && <Alert className="mt-3">{error}</Alert>}
      <div className="mt-5 flex gap-3">
        <Button loading={busy} disabled={!ready} onClick={() => void run(async () => setReview(await api.preview(draft())))}>
          راجع
        </Button>
        <Button variant="secondary" disabled={busy} onClick={onClose}>
          رجوع
        </Button>
      </div>
    </Modal>
  )
}

/** A unit under a live offer: the change must say what happens to the offer — the same terms on the new price, the
 *  unit out of the offer, or a new discount (a percentage or a set price). */
function OfferChoiceRow({ code, offer, value, busy, onChange }: { code: string; offer: { code: string; discount_ar: string }; value?: PriceOfferChoice; busy: boolean; onChange: (c: PriceOfferChoice) => void }) {
  const [replacing, setReplacing] = useState(value?.action === 'replace')
  const [pct, setPct] = useState(value?.pct ?? '')
  const [price, setPrice] = useState(value?.price ? String(value.price) : '')
  const pick = (action: 'keep' | 'drop') => (setReplacing(false), onChange({ action }))
  const on = (a: string) => (replacing ? a === 'replace' : value?.action === a)
  const chip = (a: 'keep' | 'drop' | 'replace', label: string, click: () => void) => (
    <button type="button" disabled={busy} aria-pressed={on(a)} onClick={click} className={cx('h-8 cursor-pointer rounded-lg border px-2.5 text-[12.5px]', on(a) ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
      {label}
    </button>
  )
  return (
    <div role="group" aria-label={`عرض ${code}`} className="mt-3 rounded-xl border border-bronze/30 bg-bronze/5 p-3 text-sm">
      <p>
        <bdi dir="ltr" className="font-semibold">
          {code}
        </bdi>{' '}
        عليها عرض {offer.code} ({offer.discount_ar}). هيحصل فيه إيه؟
      </p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {chip('keep', 'نفس الشروط على السعر الجديد', () => pick('keep'))}
        {chip('drop', 'تخرج من العرض', () => pick('drop'))}
        {chip('replace', 'عرض جديد', () => setReplacing(true))}
      </div>
      {replacing && (
        <div className="mt-2 flex flex-wrap items-end gap-2">
          <label className="text-[12px] text-muted">
            خصم %
            <input dir="ltr" inputMode="decimal" value={pct} onChange={(e) => (setPct(e.target.value.replace(/[^\d.]/g, '')), setPrice(''))} aria-label={`نسبة العرض الجديد ${code}`} className="mt-1 block h-9 w-20 rounded-lg border border-line-strong bg-ink/40 px-2 text-end outline-none" />
          </label>
          <span className="pb-2 text-[12px] text-faint">أو</span>
          <label className="text-[12px] text-muted">
            سعر العرض
            <input dir="ltr" inputMode="numeric" value={price} onChange={(e) => (setPrice(e.target.value.replace(/[^\d]/g, '')), setPct(''))} aria-label={`سعر العرض الجديد ${code}`} className="mt-1 block h-9 w-32 rounded-lg border border-line-strong bg-ink/40 px-2 text-end outline-none" />
          </label>
          <Button fit variant="secondary" disabled={busy || (!Number(pct) && !Number(price))} onClick={() => onChange({ action: 'replace', pct: Number(pct) ? pct : null, price: Number(price) ? Number(price) : null })}>
            طبّق
          </Button>
        </div>
      )}
    </div>
  )
}
