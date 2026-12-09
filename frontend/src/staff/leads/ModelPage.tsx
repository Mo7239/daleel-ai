// "موديل التقييم" (batch L3, admins): the lead-score model behind "الأقرب للشراء" — which version is in use and how
// it did on its test month against the current hot-lead rule, its bands, whether its percentages come true
// (calibration), what it leans on most (SHAP), the data it learned from, its report; every trained version with the
// button to use it (only one that beat the rule in its own test); and "قيّم دلوقتي" (it also scores every hour).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, Navigate } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { isApiError, leadScoreApi, type LeadModelPage } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Bars, DataTable, Panel } from '../insights/charts'
import { COLOR } from '../insights/numbers'
import { useStaffSession } from '../useStaffSession'
import { BandChip } from './bits'
import { pct } from './format'

const METHODS: { key: 'rule' | 'logistic' | 'model' | 'ceiling'; label: string; color: string }[] = [
  { key: 'rule', label: 'القاعدة الحالية (3 إشارات)', color: '#8a8378' },
  { key: 'logistic', label: 'Logistic Regression', color: COLOR.b },
  { key: 'model', label: 'الموديل (LightGBM)', color: COLOR.a },
  { key: 'ceiling', label: 'السقف (لو شفنا المستخبي)', color: COLOR.c },
]
const fmtDate = (iso: string) => new Date(iso).toLocaleString('ar-EG-u-nu-latn', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Africa/Cairo' })

export function ModelPage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => leadScoreApi(auth.client), [auth.client])
  const [data, setData] = useState<LeadModelPage | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .page(signal)
        .then((d) => (setData(d), setError(null)))
        .catch((e: unknown) => !signal?.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الموديل.')),
    [api],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    return () => ctrl.abort()
  }, [load])

  if (me && me.role !== 'admin') return <Navigate to="/" replace />

  const act = async (what: string, run: () => Promise<string>) => {
    setBusy(what)
    setNote(null)
    try {
      setNote(await run())
      await load()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'حصلت مشكلة، جرّب تاني.')
    } finally {
      setBusy(null)
    }
  }
  const activate = (version: string) => act(version, async () => (await api.activate(version), `اتفعّل ${version}. التقييم بيشتغل لوحده كل ساعة، أو دوس "قيّم دلوقتي".`))
  const runNow = () => act('run', async () => {
    const r = await api.run()
    return `اتقيّم ${r.scored} عميل: ساخن ${r.bands.hot}، دافي ${r.bands.warm}، بارد ${r.bands.cold}.`
  })

  const c = data?.compared ?? {}
  return (
    <div className="mx-auto max-w-[1300px]">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">موديل التقييم</h1>
          <p className="mt-1.5 text-sm text-muted">بيتوقع مين هيحجز أو يشتري خلال {data?.horizon_days ?? 30} يوم، وبيرتّب العملاء في "الأقرب للشراء". قاعدة العميل الساخن الحالية فاضلة زي ما هي.</p>
        </div>
        <div className="flex items-center gap-3">
          {data?.last_run && <span className="text-[12.5px] text-faint">آخر تقييم {fmtDate(data.last_run)}</span>}
          <button type="button" disabled={!data?.active || busy !== null} onClick={() => void runNow()} className="h-10 cursor-pointer rounded-xl bg-bronze px-4 text-sm font-medium text-on-bronze disabled:cursor-not-allowed disabled:opacity-40">
            {busy === 'run' ? 'بيقيّم…' : 'قيّم دلوقتي'}
          </button>
        </div>
      </header>

      {error && <Alert className="mt-4">{error}</Alert>}
      {note && <Alert tone="info" className="mt-4">{note}</Alert>}
      {!data && !error && <div aria-busy className="mt-6 h-72 animate-pulse rounded-2xl bg-card" />}

      {data && !data.active && (
        <div className="mt-6 rounded-2xl border border-bronze/25 bg-bronze/[0.05] p-5 text-sm leading-relaxed text-soft">
          {data.versions.length ? 'مفيش إصدار مفعّل: اختار واحد من الإصدارات تحت (اللي غلب القاعدة في اختباره بس).' : 'مفيش إصدارات لسه: درّب أول واحد بـ'} {!data.versions.length && <code dir="ltr" className="rounded bg-ink/50 px-1.5 py-0.5 text-[12px]">python -m scripts.train_lead_score</code>}
        </div>
      )}

      {data?.active && (
        <>
          <section aria-label="دلوقتي" className="mt-6 grid gap-3 sm:grid-cols-4">
            <div className="rounded-2xl border border-line bg-card p-5">
              <p className="text-[12.5px] text-muted">الإصدار المفعّل</p>
              <p className="mt-1.5 font-semibold" dir="ltr">{data.active.version}</p>
              <p className="mt-1 text-[11.5px] text-faint">اتدرّب {fmtDate(data.active.trained_at)}</p>
            </div>
            {(['hot', 'warm', 'cold'] as const).map((b) => (
              <Link key={b} to={`/leads?band=${b}`} className="rounded-2xl border border-line bg-card p-5 transition hover:border-bronze/30">
                <BandChip band={b} />
                <p className="mt-2 text-[28px] leading-none font-semibold tabular">{data.scored_now[b]}</p>
                <p className="mt-1 text-[11.5px] text-faint">عميل دلوقتي</p>
              </Link>
            ))}
          </section>

          <div className="mt-4 grid gap-4 lg:grid-cols-12">
            <Panel
              className="lg:col-span-7"
              title="قصاد القاعدة الحالية"
              note="لو الفريق كلّم أعلى 10% بس من العملاء كل أسبوع: كام في المية من اللي اشتروا فعلاً كانوا فيهم (على شهر اختبار الموديل ماشافهوش)"
              table={<DataTable head={['الطريقة', 'PR-AUC', 'ROC-AUC', 'يمسك في أعلى 10%', 'الدقة في أعلى 10%']} rows={METHODS.filter((m) => c[m.key]).map((m) => [m.label, n3(c[m.key]!.pr_auc), n3(c[m.key]!.roc_auc), pct(c[m.key]!.recall_top10), pct(c[m.key]!.precision_top10)])} />}
            >
              <Bars labelWidth="42%" rows={METHODS.filter((m) => c[m.key]).map((m) => ({ key: m.key, label: m.label, value: c[m.key]!.recall_top10, shown: pct(c[m.key]!.recall_top10), color: m.color, sub: `· ROC ${n3(c[m.key]!.roc_auc)}` }))} />
            </Panel>
            <Panel className="lg:col-span-5" title="الساخن والدافي" note="نسبته من العملاء، اشترى منهم كام، وبيمسك كام من كل المشترين">
              <table className="tabular w-full text-[13px]">
                <thead className="text-[12px] text-muted">
                  <tr>
                    <th className="py-1.5 text-start font-medium">التصنيف</th>
                    <th className="py-1.5 text-start font-medium">من العملاء</th>
                    <th className="py-1.5 text-start font-medium">اشترى منهم</th>
                    <th className="py-1.5 text-start font-medium">من المشترين</th>
                  </tr>
                </thead>
                <tbody>
                  {[...data.bands, ...(data.rule_hot ? [data.rule_hot] : [])].map((b, i) => (
                    <tr key={i} className={cx('border-t border-line/60', i === data.bands.length && 'text-muted')}>
                      <td className="py-2">{i === data.bands.length ? 'ساخن بالقاعدة' : <BandChip band={b.band} />}</td>
                      <td className="py-2">{pct(b.share)}</td>
                      <td className="py-2">{pct(b.buy_rate)}</td>
                      <td className="py-2">{pct(b.buyers_caught)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Panel>
            <Panel className="lg:col-span-5" title="النسب بتحصل فعلاً؟" note="العملاء مقسومين 10 مجموعات حسب النسبة اللي الموديل قالها: النقطة على الخط يعني اللي اتقال حصل" table={<DataTable head={['المتوقع', 'اللي حصل', 'عدد']} rows={data.calibration.map((r) => [pct(r.predicted), pct(r.observed), r.n])} />}>
              <Calibration points={data.calibration} />
            </Panel>
            <Panel className="lg:col-span-7" title="الموديل بيعتمد على إيه أكتر (SHAP)" note="متوسط تأثير كل ميزة على نتيجة العميل، على شهر الاختبار">
              <Bars labelWidth="40%" rows={data.importance.slice(0, 12).map((f) => ({ key: f.feature, label: f.label_ar, value: f.mean_abs_shap, shown: f.mean_abs_shap.toFixed(2), color: COLOR.a }))} />
            </Panel>
          </div>

          {data.data && (
            <p className="mt-4 rounded-2xl border border-line bg-card p-5 text-[13px] leading-relaxed text-muted">
              اتدرّب على {data.data.source.replace('simulated market', 'سوق محاكى')}: {data.data.customers.toLocaleString('en-US')} عميل على {data.data.days} يوم، اشترى منهم {data.data.buyers.toLocaleString('en-US')}. لقطات أسبوعية: تدريب {data.data.rows.train.toLocaleString('en-US')}، ضبط {data.data.rows.tune.toLocaleString('en-US')}، اختبار {data.data.rows.test.toLocaleString('en-US')}، والتقسيم بالوقت. لما يبقى فيه عملاء حقيقيين كفاية، بيتدرّب عليهم بنفس الكود.
            </p>
          )}
        </>
      )}

      {data && data.versions.length > 0 && (
        <section aria-label="الإصدارات" className="mt-6 rounded-2xl border border-line bg-card p-5">
          <h2 className="text-[15px] font-semibold">الإصدارات</h2>
          <ul className="mt-3 divide-y divide-line/60">
            {data.versions.map((v) => (
              <li key={v.version} className="flex flex-wrap items-center gap-x-5 gap-y-2 py-3 text-[13px]">
                <span className="w-44 font-medium" dir="ltr">{v.version}</span>
                <span className="text-faint">{fmtDate(v.trained_at)}</span>
                {v.model && v.rule && (
                  <span className="text-muted">
                    أعلى 10%: الموديل {pct(v.model.recall_top10)} · القاعدة {pct(v.rule.recall_top10)}
                  </span>
                )}
                <span className="ms-auto">
                  {v.active ? (
                    <span className="rounded-full bg-ok/12 px-2.5 py-1 text-[12px] text-ok-text">المفعّل</span>
                  ) : !v.fit_to_use ? (
                    <span className="text-[12px] text-faint">ماغلبش القاعدة</span>
                  ) : !v.on_disk ? (
                    <span className="text-[12px] text-faint">ملفاته مش موجودة</span>
                  ) : (
                    <button type="button" disabled={busy !== null} onClick={() => void activate(v.version)} className="h-8 cursor-pointer rounded-lg border border-bronze/40 px-3 text-[12.5px] text-bronze hover:bg-bronze/10 disabled:opacity-40">
                      {busy === v.version ? 'بيتفعّل…' : 'فعّل'}
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {data?.report_md && (
        <details className="mt-4 rounded-2xl border border-line bg-card p-5">
          <summary className="cursor-pointer text-[14px] font-semibold">تقرير التدريب كامل</summary>
          <pre className="mt-4 overflow-x-auto text-[12.5px] leading-relaxed whitespace-pre-wrap text-soft">{data.report_md}</pre>
        </details>
      )}
    </div>
  )
}

const n3 = (v: number) => v.toFixed(3)

/** Predicted against what happened, decile by decile; the dashed line is "exactly right". */
function Calibration({ points }: { points: { predicted: number; observed: number; n: number }[] }) {
  const W = 360
  const H = 220
  const P = 34
  const top = Math.max(0.05, ...points.flatMap((p) => [p.predicted, p.observed])) * 1.1
  const x = (v: number) => P + (v / top) * (W - P - 10)
  const y = (v: number) => H - P + 8 - (v / top) * (H - P - 4)
  const ticks = [0, top / 2, top]
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="المعايرة: المتوقع قصاد اللي حصل" direction="ltr">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={P} x2={W - 10} y1={y(t)} y2={y(t)} stroke="rgb(237 230 218 / 0.07)" />
          <text x={P - 6} y={y(t) + 4} textAnchor="end" className="fill-faint text-[10px]">
            {pct(t)}
          </text>
          <text x={x(t)} y={H - 6} textAnchor="middle" className="fill-faint text-[10px]">
            {pct(t)}
          </text>
        </g>
      ))}
      <line x1={x(0)} y1={y(0)} x2={x(top)} y2={y(top)} stroke="rgb(237 230 218 / 0.3)" strokeDasharray="4 4" />
      <polyline points={points.map((p) => `${x(p.predicted)},${y(p.observed)}`).join(' ')} fill="none" stroke={COLOR.a} strokeWidth={2} strokeLinejoin="round" />
      {points.map((p, i) => (
        <circle key={i} cx={x(p.predicted)} cy={y(p.observed)} r={4.5} fill={COLOR.a} stroke="#14120f" strokeWidth={2}>
          <title>{`قال ${pct(p.predicted)} · حصل ${pct(p.observed)} · ${p.n} عميل`}</title>
        </circle>
      ))}
    </svg>
  )
}
