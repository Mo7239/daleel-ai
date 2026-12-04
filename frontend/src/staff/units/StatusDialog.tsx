// اتحجزت / اتباعت / رجعت متاحة. Off the market: "لمين؟" (optional — a line on that customer's page) and, before
// confirming, the other customers whose viewings will be cancelled (each gets the "no longer available" email; the
// chosen customer's own viewing stays). Back to available: a reason, kept inside the team.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { customersApi, isApiError, type ApiClient, type CustomerRow, type DeskUnit, type DeskUnitStatus, type DeskViewing, type UnitsDeskApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'

const TITLE: Record<DeskUnitStatus, string> = { reserved: 'اتحجزت', sold: 'اتباعت', available: 'رجعت متاحة' }
const MIN_REASON = 3

type Props = { unit: DeskUnit; to: DeskUnitStatus; api: UnitsDeskApi; client: ApiClient; onClose: () => void; onDone: (unit: DeskUnit, cancelled: number) => void }

export function StatusDialog({ unit, to, api, client, onClose, onDone }: Props) {
  const customers = useMemo(() => customersApi(client), [client])
  const off = to !== 'available'
  const [q, setQ] = useState('')
  const [found, setFound] = useState<CustomerRow[]>([])
  const [who, setWho] = useState<CustomerRow | null>(null)
  const [impact, setImpact] = useState<DeskViewing[] | null>(off ? null : [])
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!off) return
    let live = true
    api
      .impact(unit.code, who?.id ?? null)
      .then((r) => live && setImpact(r.viewings))
      .catch(() => live && setImpact([]))
    return () => {
      live = false
    }
  }, [api, unit.code, who, off])
  useEffect(() => {
    if (!off || who || q.trim().length < 2) return
    const ctrl = new AbortController()
    const timer = setTimeout(() => {
      customers
        .search({ q }, ctrl.signal)
        .then((p) => setFound(p.rows.slice(0, 5)))
        .catch(() => {})
    }, 250)
    return () => (clearTimeout(timer), ctrl.abort())
  }, [customers, q, who, off])

  const confirm = async () => {
    setBusy(true)
    setError(null)
    try {
      const r = await api.setStatus(unit.code, off ? { status: to, customer_id: who?.id ?? null } : { status: to, reason: reason.trim() })
      onDone(r.unit, r.cancelled)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نغيّر الحالة. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const short = !off && reason.trim().length < MIN_REASON

  return (
    <Modal title={`${unit.code} ${to === 'sold' && unit.market === 'rent' ? 'اتأجرت' : TITLE[to]}`} busy={busy} onClose={onClose}>
      <p className="mt-2 text-sm text-muted">{off ? 'هتختفي من الموقع ومن ترشيحات دليل على طول.' : 'هترجع على الموقع ولدليل على طول.'}</p>
      {error && <Alert className="mt-4">{error}</Alert>}
      {off ? (
        <div className="mt-4">
          <label htmlFor="status-customer" className="text-sm text-soft">
            لمين؟ <span className="text-faint">(اختياري، بيتكتب في صفحة العميل)</span>
          </label>
          {who ? (
            <div className="mt-1.5 flex h-10 items-center justify-between rounded-xl border border-bronze/40 bg-bronze/8 px-3 text-sm">
              <span>
                {who.full_name} {who.phone && <bdi dir="ltr" className="text-muted">· {who.phone}</bdi>}
              </span>
              <button type="button" onClick={() => setWho(null)} className="cursor-pointer text-faint hover:text-cream">
                غيّر
              </button>
            </div>
          ) : (
            <>
              <input id="status-customer" value={q} onChange={(e) => setQ(e.target.value)} placeholder="دوّر بالاسم أو الموبايل" className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm outline-none focus:border-bronze/60" />
              {q.trim().length >= 2 && found.length > 0 && (
                <ul className="mt-1.5 overflow-hidden rounded-xl border border-line">
                  {found.map((c) => (
                    <li key={c.id}>
                      <button type="button" onClick={() => (setWho(c), setQ(''))} className="flex w-full cursor-pointer justify-between px-3 py-2 text-start text-sm hover:bg-cream/5">
                        <span>{c.full_name}</span>
                        {c.phone && (
                          <bdi dir="ltr" className="text-muted">
                            {c.phone}
                          </bdi>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
          <div className={cx('mt-4 rounded-xl border p-3.5 text-sm', impact?.length ? 'border-warn/35 bg-warn/8' : 'border-line')}>
            {impact === null ? (
              <p className="text-muted">بنشوف المعاينات…</p>
            ) : impact.length === 0 ? (
              <p className="text-muted">مفيش عملاء تانيين حاجزين يعاينوها.</p>
            ) : (
              <>
                <p className="font-medium text-warn">{impact.length === 1 ? 'فيه عميل تاني حاجز يعاينها:' : `فيه ${impact.length} عملاء تانيين حاجزين يعاينوها:`}</p>
                <ul className="mt-2 text-soft">
                  {impact.map((v) => (
                    <li key={v.code}>
                      {v.customer} · {v.when_ar}
                    </li>
                  ))}
                </ul>
                <p className="mt-2 text-[12.5px] text-muted">
                  {impact.length === 1 ? 'معاينته هتتلغي وهيوصله إيميل إن الوحدة مبقتش متاحة ويختار غيرها.' : 'معاينتهم هتتلغي وهيوصلهم إيميل إن الوحدة مبقتش متاحة ويختاروا غيرها.'}
                </p>
              </>
            )}
          </div>
        </div>
      ) : (
        <div className="mt-4">
          <label htmlFor="status-reason" className="text-sm text-soft">
            ليه رجعت متاحة؟ <span className="text-faint">(بيفضل جوه الفريق)</span>
          </label>
          <textarea id="status-reason" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="مثلًا: الحجز اتلغى، العميل مدفعش" className="mt-1.5 w-full resize-none rounded-xl border border-line-strong bg-ink/40 px-3.5 py-2.5 text-sm outline-none focus:border-bronze/60" />
        </div>
      )}
      <div className="mt-5 flex gap-3">
        <Button loading={busy} disabled={short || (off && impact === null)} onClick={() => void confirm()}>
          أكّد
        </Button>
        <Button variant="secondary" disabled={busy} onClick={onClose}>
          رجوع
        </Button>
      </div>
    </Modal>
  )
}
