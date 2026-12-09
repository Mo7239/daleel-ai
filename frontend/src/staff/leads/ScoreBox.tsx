// A customer's lead score on their page (batch L3): how likely they are to reserve or buy within 30 days, its band,
// and its reasons in plain sight; "ليه النسبة دي؟" opens the SHAP waterfall. Nothing at all when they haven't been
// scored (no active version, or not an active lead).
import { useEffect, useMemo, useState } from 'react'

import { leadScoreApi, type ScoredLead } from '@/lib/api'

import { useStaffSession } from '../useStaffSession'
import { BandChip, Reasons } from './bits'
import { ExplainModal } from './ExplainModal'
import { pct } from './format'

export function ScoreBox({ customerId, name }: { customerId: string; name: string }) {
  const { auth } = useStaffSession()
  const api = useMemo(() => leadScoreApi(auth.client), [auth.client])
  const [latest, setLatest] = useState<ScoredLead[] | null>(null)
  const [open, setOpen] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .customer(customerId, ctrl.signal)
      .then((d) => setLatest(d.leads.flatMap((l) => (l.latest ? [l.latest] : []))))
      .catch(() => !ctrl.signal.aborted && setLatest([])) // the score is extra: its absence never breaks the page
    return () => ctrl.abort()
  }, [api, customerId])

  if (!latest?.length) return null
  return (
    <section aria-label="الأقرب للشراء" className="rounded-xl border border-bronze/25 bg-bronze/[0.04] p-4">
      <h3 className="text-sm font-semibold">احتمال يشتري خلال 30 يوم</h3>
      {latest.map((s) => (
        <div key={s.lead_id} className="mt-3">
          <div className="flex items-center gap-3">
            <p className="text-[26px] leading-none font-semibold tabular">{pct(s.probability)}</p>
            <BandChip band={s.band} />
            {latest.length > 1 && <span className="text-[11.5px] text-faint">{s.project_code}</span>}
          </div>
          <div className="mt-3">
            <Reasons up={s.reasons_for} down={s.reasons_against} compact />
          </div>
        </div>
      ))}
      <button type="button" onClick={() => setOpen(true)} className="mt-4 cursor-pointer text-[13px] text-bronze hover:underline">
        ليه النسبة دي؟
      </button>
      {open && <ExplainModal customerId={customerId} name={name} page={false} onClose={() => setOpen(false)} />}
    </section>
  )
}
