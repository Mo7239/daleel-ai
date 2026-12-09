// "ليه النسبة دي؟" (batch L3): a customer's score opened up — for each of their projects: the score and its band, how
// it moved over time, the reasons, and the SHAP waterfall of it right now. Opened from a customer's card on the board,
// or from their page.
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { isApiError, leadScoreApi, type CustomerScore } from '@/lib/api'

import { Spark } from '../insights/charts'
import { Modal } from '../Modal'
import { useStaffSession } from '../useStaffSession'
import { BandChip, Reasons } from './bits'
import { pct } from './format'
import { Waterfall } from './Waterfall'

export function ExplainModal({ customerId, name, onClose, page = true }: { customerId: string; name: string; onClose: () => void; page?: boolean }) {
  const { auth } = useStaffSession()
  const api = useMemo(() => leadScoreApi(auth.client), [auth.client])
  const [data, setData] = useState<CustomerScore | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .customer(customerId, ctrl.signal)
      .then(setData)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب التقييم.'))
    return () => ctrl.abort()
  }, [api, customerId])

  return (
    <Modal title={`ليه نسبة ${name}؟`} wide onClose={onClose}>
      {error && <Alert className="mt-4">{error}</Alert>}
      {!data && !error && <div aria-busy className="mt-4 h-64 animate-pulse rounded-xl bg-cream/[0.04]" />}
      {data && data.leads.length === 0 && <p className="mt-4 text-sm text-muted">العميل ده لسه ماتقيّمش: التقييم بيشمل اللي ليهم نشاط في آخر 30 يوم ولسه ماشتروش.</p>}
      {data?.leads.map((lead, i) => (
        <section key={lead.latest?.lead_id ?? i} className="mt-5 first:mt-4">
          {lead.latest && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <BandChip band={lead.latest.band} />
                <p className="text-[26px] leading-none font-semibold tabular">{pct(lead.latest.probability)}</p>
                <p className="text-[12.5px] text-muted">احتمال يحجز أو يشتري خلال 30 يوم{data.leads.length > 1 ? ` · ${lead.latest.project_code}` : ''}</p>
              </div>
              {lead.history.length > 1 && (
                <div className="flex items-center gap-2 text-[11.5px] text-faint">
                  <span>اتغيرت إزاي</span>
                  <Spark values={[...lead.history].reverse().map((h) => h.probability)} label={`نسبة ${name} مع الوقت`} />
                </div>
              )}
            </div>
          )}
          {lead.latest && (
            <div className="mt-4 rounded-xl border border-line/70 bg-ink/30 p-4">
              <Reasons up={lead.latest.reasons_for} down={lead.latest.reasons_against} />
            </div>
          )}
          {lead.explained ? (
            <div className="mt-5">
              <h3 className="mb-3 text-[14px] font-semibold">كل ميزة وصّلت النسبة لفين (SHAP)</h3>
              <Waterfall explained={lead.explained} name={name} />
            </div>
          ) : (
            <p className="mt-4 text-[12.5px] text-faint">التفصيل الكامل بيظهر لما يكون فيه إصدار مفعّل من موديل التقييم.</p>
          )}
        </section>
      ))}
      {page && (
        <div className="mt-6 flex justify-end">
          <Link to={`/customers/${customerId}`} className="rounded-lg border border-line-strong px-3 py-2 text-[13px] text-soft hover:border-bronze/50 hover:text-bronze">
            صفحة العميل
          </Link>
        </div>
      )}
    </Modal>
  )
}
