// "المؤشرات" (admins only): the whole system on one page, asked again every minute while it is open.
//   on top     the period (النهارده · 7 · 30 · 90 يوم · الشهر ده), "مباشر" with the time of the last update, and — only
//              when there are simulated customers — a switch that counts them in, with a banner saying so
//   الخلاصة   the few sentences worth knowing now (worked out from the numbers by fixed rules), the urgent first,
//              each with where to act
//   then       8 headline numbers (change vs the period before, a line per day), and the sections: المبيعات ·
//              المخزون · العملاء والطلب · دليل · الفريق والخدمة
// Every number is what the API sent: nothing is estimated here.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon, type IconName } from '@/components/ui/Icon'
import { insightsApi, isApiError, type Headline, type Insights, type InsightsPeriod, type Kpi, type Tone } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { Bars, CountUp, DataTable, DayChart, DayTable, Empty, Legend, Meter, PairBars, Panel, Segmented, Spark, type Series } from './charts'
import { pct as chance } from '../leads/format'
import { COLOR, fmtMoney, fmtNum } from './numbers'

const REFRESH_MS = 60_000 // the page asks again every minute while it is open (and visible)
const PERIODS: { key: InsightsPeriod; label: string }[] = [
  { key: 'today', label: 'النهارده' },
  { key: '7d', label: '7 أيام' },
  { key: '30d', label: '30 يوم' },
  { key: '90d', label: '90 يوم' },
  { key: 'month', label: 'الشهر ده' },
]
const SECTIONS = [
  { id: 'sales', label: 'المبيعات' },
  { id: 'stock', label: 'المخزون' },
  { id: 'demand', label: 'العملاء والطلب' },
  { id: 'agent', label: 'دليل' },
  { id: 'team', label: 'الفريق والخدمة' },
]
const TONE: Record<Tone, { label: string; icon: IconName; text: string; dot: string }> = {
  watch: { label: 'محتاج انتباه', icon: 'bell', text: 'text-late-text', dot: 'bg-late' },
  good: { label: 'كويس', icon: 'check', text: 'text-ok-text', dot: 'bg-ok' },
  info: { label: 'للعلم', icon: 'info', text: 'text-soft', dot: 'bg-graphite' },
}
const STATUS_AR = { available: 'متاحة', reserved: 'محجوزة', sold: 'مباعة' } as const
const clock = (iso: string) => new Date(iso).toLocaleTimeString('ar-EG-u-nu-latn', { hour: 'numeric', minute: '2-digit', timeZone: 'Africa/Cairo' })
const minutes = (m: number | null) => (m === null ? '—' : m < 60 ? `${fmtNum(Math.round(m))} دقيقة` : `${fmtNum(Math.round((m / 60) * 10) / 10)} ساعة`)
const pct = (v: number | null) => (v === null ? '—' : `${fmtNum(v)}%`)

export function InsightsPage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => insightsApi(auth.client), [auth.client])
  const [params, setParams] = useSearchParams()
  const period = (PERIODS.find((p) => p.key === params.get('period'))?.key ?? '30d') as InsightsPeriod
  const demo = params.get('demo') === '1'
  const [data, setData] = useState<Insights | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(
    (signal: AbortSignal) =>
      api
        .overview(period, demo, signal)
        .then((d) => (setData(d), setError(null)))
        .catch((e: unknown) => !signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الأرقام.')),
    [api, period, demo],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    const timer = setInterval(() => !document.hidden && void load(ctrl.signal), REFRESH_MS)
    return () => (ctrl.abort(), clearInterval(timer))
  }, [load])

  if (me && me.role !== 'admin') return <Navigate to="/" replace />
  const shown = data && data.period === period && data.demo === demo ? data : null
  const pick = (next: { period?: InsightsPeriod; demo?: boolean }) => {
    const p = next.period ?? period
    const d = next.demo ?? demo
    setParams({ ...(p === '30d' ? {} : { period: p }), ...(d ? { demo: '1' } : {}) }, { replace: true })
  }

  return (
    <div className="mx-auto max-w-[1360px]">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="flex items-center gap-2 text-[12.5px] text-muted">
            <span className="relative flex size-2">
              <span className="absolute inset-0 animate-ping rounded-full bg-ok/60" />
              <span className="relative size-2 rounded-full bg-ok" />
            </span>
            مباشر{shown ? ` · اتحدّث ${clock(shown.generated_at)}` : ''} · بيتحدّث كل دقيقة
          </p>
          <h1 className="mt-1.5 font-kufi text-[30px] font-bold">المؤشرات</h1>
          <p className="mt-1 text-sm text-muted">السيستم كله في صفحة واحدة، من اللي اتسجل فعلاً{shown ? ` · ${shown.period_ar}` : ''}.</p>
        </div>
        <div className="flex flex-col items-end gap-2.5">
          <nav aria-label="الفترة" className="flex rounded-xl border border-line bg-card p-1 text-[13px]">
            {PERIODS.map((p) => (
              <button key={p.key} type="button" aria-pressed={p.key === period} onClick={() => pick({ period: p.key })} className={cx('h-8 cursor-pointer rounded-lg px-3 transition', p.key === period ? 'bg-bronze/15 text-bronze' : 'text-soft hover:text-cream')}>
                {p.label}
              </button>
            ))}
          </nav>
          {(data?.has_demo || demo) && (
            <label className="flex cursor-pointer items-center gap-2 text-[12.5px] text-muted">
              <input type="checkbox" checked={demo} onChange={(e) => pick({ demo: e.target.checked })} className="accent-[#c98a4b]" />
              ضمّن العملاء التجريبيين
            </label>
          )}
        </div>
      </header>

      {demo && <Alert tone="info" className="mt-5">الأرقام دي فيها عملاء تجريبيين (محاكاة لسلوك العملاء على الموقع)، مش عملاء حقيقيين.</Alert>}
      {error && <Alert className="mt-5">{error}</Alert>}
      {!shown && !error && <div aria-busy className="mt-6 h-[420px] animate-pulse rounded-2xl bg-card" />}
      {shown && <Board d={shown} />}
    </div>
  )
}

function Board({ d }: { d: Insights }) {
  return (
    <>
      <Headlines items={d.headlines} />
      <section aria-label="الأرقام الأساسية" className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {d.kpis.map((k, i) => (
          <KpiTile key={k.key} k={k} i={i} />
        ))}
      </section>
      <nav aria-label="الأقسام" className="sticky top-[65px] z-10 -mx-1 mt-8 flex gap-1.5 overflow-x-auto bg-ink/85 px-1 py-2 backdrop-blur lg:top-0">
        {SECTIONS.map((s) => (
          <a key={s.id} href={`#${s.id}`} className="h-8 shrink-0 rounded-lg border border-line px-3 text-[13px] leading-8 text-soft hover:border-bronze/40 hover:text-bronze">
            {s.label}
          </a>
        ))}
      </nav>
      <Sales d={d} />
      <Stock d={d} />
      <Demand d={d} />
      <Agent d={d} />
      <Team d={d} />
    </>
  )
}

// ------------------------------------------------------------------------------------------------ الخلاصة
function Headlines({ items }: { items: Headline[] }) {
  return (
    <section aria-label="خلاصة الخلاصة" className="animate-rise relative mt-6 overflow-hidden rounded-2xl border border-bronze/20 bg-gradient-to-l from-bronze/[0.07] via-card to-card p-6">
      <div aria-hidden className="pointer-events-none absolute -top-24 -left-24 size-64 rounded-full bg-bronze/10 blur-3xl" />
      <h2 className="flex items-center gap-2 font-kufi text-xl font-bold">
        <Icon name="spark" size={18} className="text-bronze" />
        خلاصة الخلاصة
      </h2>
      {items.length === 0 ? (
        <p className="mt-3 text-sm text-muted">مفيش حاجة محتاجة انتباهك دلوقتي. كل الأرقام في مكانها.</p>
      ) : (
        <ol className="relative mt-4 grid gap-2.5 lg:grid-cols-2">
          {items.map((h, i) => {
            const t = TONE[h.tone]
            const body = (
              <>
                <span className={cx('mt-0.5 flex shrink-0 items-center gap-1.5 text-[11.5px] font-medium', t.text)}>
                  <Icon name={t.icon} size={14} />
                  {t.label}
                </span>
                <span className="flex-1 text-[14px] leading-relaxed">{h.text_ar}</span>
                {h.link && <Icon name="chevronEnd" size={16} className="mt-0.5 shrink-0 text-faint transition group-hover:text-bronze" />}
              </>
            )
            const cls = 'group flex items-start gap-3 rounded-xl border border-line/70 bg-ink/40 px-4 py-3'
            return (
              <li key={h.text_ar} className="animate-rise" style={{ animationDelay: `${120 + i * 70}ms` }}>
                {h.link ? (
                  <Link to={h.link} className={cx(cls, 'transition hover:border-bronze/30')}>
                    {body}
                  </Link>
                ) : (
                  <div className={cls}>{body}</div>
                )}
              </li>
            )
          })}
        </ol>
      )}
    </section>
  )
}

// ------------------------------------------------------------------------------------------------ KPI tiles
function KpiTile({ k, i }: { k: Kpi; i: number }) {
  const fmt = k.money ? fmtMoney : fmtNum
  const up = k.delta_pct !== null && k.delta_pct > 0
  const good = k.delta_pct === null || k.delta_pct === 0 ? null : up === k.good_when_up
  return (
    <article aria-label={k.label_ar} className="animate-rise flex flex-col rounded-2xl border border-line bg-card p-5" style={{ animationDelay: `${i * 50}ms` }}>
      <p className="text-[13px] text-muted">{k.label_ar}</p>
      <div className="mt-2 flex items-end justify-between gap-3">
        <p className="text-[30px] leading-none font-semibold">
          <CountUp value={k.value} format={fmt} />
          {k.unit_ar && <span className="ms-1.5 text-[13px] font-normal text-faint">{k.unit_ar}</span>}
        </p>
        <Spark values={k.spark} label={`${k.label_ar} يوم بيوم`} />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px]">
        {k.delta_pct !== null && (
          <span className={cx('flex items-center gap-1 font-medium', good === null ? 'text-muted' : good ? 'text-ok-text' : 'text-late-text')}>
            <svg aria-hidden viewBox="0 0 10 10" className={cx('size-2.5', !up && 'rotate-180')}>
              <path d="M5 1 9 8H1z" fill="currentColor" />
            </svg>
            {fmtNum(Math.abs(k.delta_pct))}% عن الفترة اللي قبلها
          </span>
        )}
        {k.hint_ar && <span className="text-faint">{k.hint_ar}</span>}
      </div>
    </article>
  )
}

// ------------------------------------------------------------------------------------------------ sections
function Section({ id, title, note, children }: { id: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-h`} className="mt-10 scroll-mt-24">
      <h2 id={`${id}-h`} className="font-kufi text-[22px] font-bold">
        {title}
      </h2>
      <p className="mt-1 text-[13px] text-muted">{note}</p>
      <div className="mt-4 grid gap-4 lg:grid-cols-12">{children}</div>
    </section>
  )
}

function Figure({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="rounded-xl bg-cream/[0.035] p-4">
      <p className="text-[12px] text-muted">{label}</p>
      <p className="mt-1.5 text-[22px] leading-tight font-semibold">{value}</p>
      {hint && <p className="mt-1 text-[11.5px] text-faint">{hint}</p>}
    </div>
  )
}

function Sales({ d }: { d: Insights }) {
  const s = d.sales
  const value: Series[] = [{ key: 'value', label: 'قيمة المبيعات', color: COLOR.a, area: true }]
  const counts: Series[] = [
    { key: 'sold', label: 'اتباعت', color: COLOR.a },
    { key: 'reserved', label: 'اتحجزت', color: COLOR.b },
  ]
  const m2 = s.sold_m2_egp && s.available_m2_egp ? ((s.sold_m2_egp - s.available_m2_egp) / s.available_m2_egp) * 100 : null
  return (
    <Section id="sales" title="المبيعات" note="كل وحدة الفريق غيّرها لمباعة أو محجوزة، وقيمتها بآخر سعر معتمد ليها.">
      <Panel className="lg:col-span-8" title="قيمة المبيعات يوم بيوم" note={`${fmtMoney(s.daily.reduce((a, x) => a + (x.values.value ?? 0), 0))} جنيه في الأيام اللي في الرسم`} table={<DayTable days={s.daily} series={value} format={fmtMoney} />}>
        <DayChart days={s.daily} series={value} format={fmtMoney} label="قيمة المبيعات يوم بيوم" />
      </Panel>
      <Panel className="lg:col-span-4" title="السرعة والسعر">
        <div className="grid grid-cols-2 gap-3">
          <Figure label="بيتباع في الشهر" value={`${fmtNum(s.per_month)} وحدة`} hint="متوسط آخر 90 يوم" />
          <Figure label="المتاح يخلص في" value={s.months_left === null ? '—' : `${fmtNum(s.months_left)} شهر`} hint="بنفس السرعة" />
          <Figure label="متر المباع" value={s.sold_m2_egp ? fmtMoney(s.sold_m2_egp) : '—'} hint="متوسط في الفترة" />
          <Figure label="متر المتاح" value={s.available_m2_egp ? fmtMoney(s.available_m2_egp) : '—'} hint={m2 === null ? 'دلوقتي' : `المباع ${m2 >= 0 ? 'أغلى' : 'أرخص'} بـ ${fmtNum(Math.abs(Math.round(m2)))}%`} />
        </div>
      </Panel>
      <Panel className="lg:col-span-5" title="اتباع واتحجز يوم بيوم" legend={<Legend items={counts} />} table={<DayTable days={s.daily} series={counts} />}>
        <DayChart days={s.daily} series={counts} height={170} label="الوحدات اللي اتباعت واتحجزت يوم بيوم" />
      </Panel>
      <Panel className="lg:col-span-3" title="حسب النوع" note="مباعة ومحجوزة في الفترة">
        <Bars rows={s.by_type.map((t) => ({ key: t.key, label: t.label_ar, value: t.count, sub: t.value ? fmtMoney(t.value) : undefined }))} empty="متباعش حاجة في الفترة دي." labelWidth="45%" />
      </Panel>
      <Panel className="lg:col-span-4" title="المراحل" note="اللي اتباع واتحجز من كل مرحلة، ونسبة الإنشاء">
        <ul className="flex flex-col gap-4">
          {s.by_phase.map((p) => (
            <li key={p.key}>
              <div className="flex items-baseline justify-between text-[13px]">
                <span className="text-soft">{p.label_ar}</span>
                <span className="tabular text-[12px] text-faint">
                  <b className="font-semibold text-cream">{Math.round((p.taken / Math.max(1, p.total)) * 100)}%</b> · {p.taken} من {p.total}
                </span>
              </div>
              <div className="mt-1.5">
                <Meter value={p.taken} max={p.total} />
              </div>
              {p.construction_pct !== null && <p className="mt-1 text-[11.5px] text-faint">الإنشاء {p.construction_pct}%</p>}
            </li>
          ))}
        </ul>
      </Panel>
    </Section>
  )
}

function Stock({ d }: { d: Insights }) {
  const inv = d.inventory
  const groups = [...new Set(inv.buildings.map((b) => b.group_ar))]
  return (
    <Section id="stock" title="المخزون" note="كل وحدة معروضة دلوقتي: اتباعت، اتحجزت، ولا لسه متاحة.">
      <Panel
        className="lg:col-span-7"
        title="العماير"
        legend={<Legend items={[{ label: 'مباعة', color: COLOR.a }, { label: 'محجوزة', color: COLOR.b }, { label: 'متاحة', color: '', track: true }]} />}
        table={<DataTable head={['المكان', 'مباعة', 'محجوزة', 'متاحة']} rows={inv.buildings.map((b) => [`${b.group_ar} · ${b.label_ar}`, b.sold, b.reserved, b.available])} />}
      >
        <div className="flex flex-col gap-5">
          {groups.map((g) => (
            <div key={g}>
              {groups.length > 1 && <p className="mb-2 text-[12px] text-faint">{g}</p>}
              <ul className="flex flex-col gap-2.5">
                {inv.buildings
                  .filter((b) => b.group_ar === g)
                  .map((b) => (
                    <li key={b.key} className="grid grid-cols-[92px_1fr_auto] items-center gap-3 text-[13px]">
                      <span className="text-soft">{b.label_ar}</span>
                      <Segmented label={b.label_ar} parts={[{ label: 'مباعة', value: b.sold, color: COLOR.a }, { label: 'محجوزة', value: b.reserved, color: COLOR.b }, { label: 'متاحة', value: b.available, color: null }]} />
                      <span className="tabular w-[7ch] text-end text-[12px] text-muted">{b.available} متاحة</span>
                    </li>
                  ))}
              </ul>
            </div>
          ))}
        </div>
      </Panel>
      <div className="grid content-start gap-4 lg:col-span-5">
        <div className="grid grid-cols-2 gap-3">
          <Figure label="قيمة المتاح" value={<CountUp value={inv.available_value_egp} format={fmtMoney} />} hint="بالأسعار المعتمدة النهارده" />
          <Figure
            label="المتاح حسب السوق"
            value={
              <span className="flex flex-col gap-0.5 text-[14px] font-normal">
                {inv.markets.map((m) => (
                  <span key={m.key} className="flex justify-between gap-3">
                    <span className="text-soft">{m.label_ar}</span>
                    <b className="tabular font-semibold">{m.available}</b>
                  </span>
                ))}
              </span>
            }
          />
          <Figure label="سعرها خلص ومستخبية" value={<span className={inv.price_updating ? 'text-late-text' : ''}>{inv.price_updating}</span>} hint="وحدات متاحة محتاجة تجديد سعر" />
          <Figure label="طلبات أسعار مستنية" value={<span className={inv.price_requests_pending ? 'text-warn-text' : ''}>{inv.price_requests_pending}</span>} hint="مستنية موافقتك" />
        </div>
        <Panel title="معروضة من بدري ومحدش بيبص عليها" note="أكتر من 60 يوم، وأقل من 3 مشاهدات: مرشحة لعرض">
          {inv.stale.length ? (
            <ul className="flex flex-col divide-y divide-line/60 text-[13px]">
              {inv.stale.map((u) => (
                <li key={u.code} className="flex items-center justify-between py-2">
                  <Link to={`/units/${u.code}`} className="hover:text-bronze">
                    {u.label_ar}
                  </Link>
                  <span className="tabular text-[12px] text-faint">
                    {u.days_listed} يوم · {u.views} مشاهدة
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <Empty text="كل الوحدات المعروضة بيتشاف عليها." />
          )}
        </Panel>
      </div>
    </Section>
  )
}

function Demand({ d }: { d: Insights }) {
  const c = d.customers
  const first = c.funnel.steps[0]?.count ?? 0
  const fresh: Series[] = [{ key: 'new', label: 'عملاء جدد', color: COLOR.b, area: true }]
  const pair = { a: { label: 'عملاء بيدوّروا', color: COLOR.a }, b: { label: 'وحدات متاحة', color: COLOR.b } }
  return (
    <Section id="demand" title="العملاء والطلب" note="مين جه، وصل لفين، وبيدوّر على إيه قصاد اللي عندنا.">
      <Panel className="lg:col-span-7" title="رحلة العميل" note={c.funnel.worst_from ? `أكبر وقعة: من "${c.funnel.worst_from}" لـ "${c.funnel.worst_to}" (${fmtNum(c.funnel.worst_drop_pct ?? 0)}% مكمّلوش)` : 'العملاء اللي سجلوا في الفترة، كل واحد وصل لفين'}>
        <ol className="flex flex-col gap-2.5">
          {c.funnel.steps.map((s, i) => {
            const prev = c.funnel.steps[i - 1]
            const worst = prev && prev.label_ar === c.funnel.worst_from
            return (
              <li key={s.key} className="grid grid-cols-[96px_1fr_88px] items-center gap-3 text-[13px]">
                <span className="text-soft">{s.label_ar}</span>
                <span className="h-7 rounded-[4px]" style={{ background: 'rgb(237 230 218 / 0.05)' }}>
                  <span className="animate-grow flex h-full origin-right items-center rounded-e-[4px] px-2 text-[11.5px] font-semibold text-[#140f0a]" style={{ width: `${first && s.count ? Math.max(2, (s.count / first) * 100) : 0}%`, background: i === 0 ? COLOR.b : COLOR.a, opacity: 1 - i * 0.09, animationDelay: `${i * 80}ms` }}>
                    {first && s.count / first >= 0.12 ? s.count : ''}
                  </span>
                </span>
                <span className={cx('tabular text-end text-[12px]', worst ? 'text-late-text' : 'text-faint')}>
                  {first && s.count / first < 0.12 ? `${s.count} · ` : ''}
                  {first ? `${Math.round((s.count / first) * 100)}%` : '—'}
                </span>
              </li>
            )
          })}
        </ol>
      </Panel>
      <Panel className="lg:col-span-5" title="عملاء جدد يوم بيوم" note={c.channels.length ? `المحادثات: ${c.channels.map((x) => `${x.label_ar} ${x.count}`).join(' · ')}` : undefined} table={<DayTable days={c.daily_new} series={fresh} />}>
        <DayChart days={c.daily_new} series={fresh} height={170} label="عملاء جدد يوم بيوم" />
      </Panel>
      <Panel className="lg:col-span-6" title="الطلب قصاد المتاح: النوع" legend={<Legend items={[pair.a, pair.b]} />} table={<DataTable head={['النوع', pair.a.label, pair.b.label]} rows={c.demand_types.map((r) => [r.label_ar, r.demand, r.supply])} />}>
        <PairBars rows={c.demand_types.map((r) => ({ key: r.key, label: r.label_ar, a: r.demand, b: r.supply }))} a={pair.a} b={pair.b} empty="مفيش تفضيلات عملاء متسجلة لسه." />
      </Panel>
      <Panel className="lg:col-span-6" title="الطلب قصاد المتاح: الميزانية" legend={<Legend items={[pair.a, pair.b]} />} table={<DataTable head={['الميزانية', pair.a.label, pair.b.label]} rows={c.demand_budgets.map((r) => [r.label_ar, r.demand, r.supply])} />}>
        <PairBars rows={c.demand_budgets.map((r) => ({ key: r.key, label: r.label_ar, a: r.demand, b: r.supply }))} a={pair.a} b={pair.b} empty="مفيش ميزانيات متسجلة لسه." />
      </Panel>
      <Panel className="lg:col-span-4" title="أكتر فلاتر بيستخدموها" note="في صفحة الوحدات، في الفترة">
        <Bars rows={c.filters.map((f) => ({ key: f.key, label: f.label_ar, value: f.count, color: COLOR.c }))} empty="محدش استخدم الفلاتر في الفترة دي." />
      </Panel>
      <Panel className="lg:col-span-8" title="أكتر وحدات عليها اهتمام" note="مشاهدات، ومفضلة (×3)، وسؤال دليل عنها (×4)" table={<DataTable head={['الوحدة', 'الحالة', 'مشاهدات', 'مفضلة', 'سألوا دليل']} rows={c.top_units.map((u) => [u.label_ar, STATUS_AR[u.status], u.views, u.favorites, u.asks])} />}>
        <Bars labelWidth="42%" rows={c.top_units.map((u) => ({ key: u.code, label: u.label_ar, sub: STATUS_AR[u.status], value: u.score, shown: `${u.views} · ${u.favorites} · ${u.asks}` }))} empty="محدش فتح وحدات في الفترة دي." />
        {c.top_units.length > 0 && <p className="mt-3 text-[11.5px] text-faint">الأرقام: مشاهدات · مفضلة · سألوا دليل</p>}
      </Panel>
      <Panel
        className="lg:col-span-7"
        title="أسخن العملاء دلوقتي"
        note={
          c.hot_source === 'model' ? (
            <>
              من موديل التقييم: احتمال يحجز أو يشتري خلال 30 يوم، وأسبابه.{' '}
              <Link to="/leads" className="text-bronze hover:underline">
                الأقرب للشراء
              </Link>
            </>
          ) : (
            'من إشارات واضحة: معاينة جاية، رجوع لنفس الوحدة، مفضلة، أسئلة لدليل، ناوي يشتري قريب'
          )
        }
      >
        {c.hot.length ? (
          <ol className="flex flex-col divide-y divide-line/60">
            {c.hot.map((h, i) => (
              <li key={h.customer_id} className="flex items-start gap-3 py-2.5">
                <span className="tabular mt-0.5 w-5 text-[12px] text-faint">{i + 1}</span>
                <div className="min-w-0 flex-1">
                  <Link to={`/customers/${h.customer_id}`} className="text-[14px] font-medium hover:text-bronze">
                    {h.name}
                  </Link>
                  <p className="mt-1 flex flex-wrap gap-1.5">
                    {h.signals_ar.map((s) => (
                      <span key={s} className="rounded-md bg-cream/[0.05] px-2 py-0.5 text-[11.5px] text-soft">
                        {s}
                      </span>
                    ))}
                  </p>
                </div>
                <span className="flex w-16 shrink-0 flex-col items-end gap-1 pt-0.5">
                  {h.probability != null && <span className="tabular text-[13px] font-semibold">{chance(h.probability)}</span>}
                  <span className="w-full">
                    <Meter value={h.score} max={c.hot[0]?.score ?? h.score} />
                  </span>
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <Empty text="مفيش عملاء عليهم إشارات قوية في الفترة دي." />
        )}
      </Panel>
      <Panel className="lg:col-span-5" title="أقل وحدات عليها اهتمام" note="وحدات متاحة، بأقل مشاهدات ومفضلة وأسئلة في الفترة">
        <ul className="flex flex-col divide-y divide-line/60 text-[13px]">
          {c.cold_units.map((u) => (
            <li key={u.code} className="flex items-center justify-between py-2">
              <Link to={`/units/${u.code}`} className="hover:text-bronze">
                {u.label_ar}
              </Link>
              <span className="tabular text-[12px] text-faint">{u.views} مشاهدة</span>
            </li>
          ))}
        </ul>
      </Panel>
    </Section>
  )
}

function Agent({ d }: { d: Insights }) {
  const a = d.agent
  const talk: Series[] = [
    { key: 'conversations', label: 'محادثات', color: COLOR.a, area: true },
    { key: 'messages', label: 'رسايل العملاء', color: COLOR.b },
  ]
  return (
    <Section id="agent" title="دليل" note="المساعد الذكي: بيكلم كام عميل، بيحوّل إمتى ولمين، وبيستخدم إيه.">
      <Panel className="lg:col-span-7" title="المحادثات والرسايل يوم بيوم" legend={<Legend items={talk} />} table={<DayTable days={a.daily} series={talk} />}>
        <DayChart days={a.daily} series={talk} label="محادثات دليل ورسايل العملاء يوم بيوم" />
      </Panel>
      <div className="grid grid-cols-2 content-start gap-3 lg:col-span-5">
        <Figure label="محادثات" value={<CountUp value={a.conversations} format={fmtNum} />} />
        <Figure label="رسايل في المحادثة" value={a.messages_per_conversation === null ? '—' : fmtNum(a.messages_per_conversation)} hint="متوسط رسايل العميل" />
        <Figure label="اتحوّلت للفريق" value={pct(a.handoff_rate_pct)} hint="من العملاء اللي كلموه" />
        <Figure label="بيرد في" value={a.median_reply_s === null ? '—' : `${fmtNum(a.median_reply_s)} ثانية`} hint="الوقت المعتاد للرد" />
        <Figure label="انتهت بحجز معاينة" value={a.led_to_viewing} hint="عملاء كلموه وحجزوا" />
        <Figure label="بالصوت" value={a.voice_messages} hint={a.no_source ? `مالقاش إجابة ${a.no_source} مرة` : 'محادثات صوتية'} />
      </div>
      <Panel className="lg:col-span-6" title="ليه بيحوّل للفريق" note="من الطلبات اللي اتفتحت في الفترة">
        <Bars rows={a.reasons.map((r) => ({ key: r.key, label: r.label_ar, value: r.count, shown: `${fmtNum(r.value)}%`, color: COLOR.c }))} empty="محوّلش حاجة في الفترة دي." />
      </Panel>
      <Panel className="lg:col-span-6" title="الأدوات اللي بيستخدمها" note="كل مرة دليل جاب معلومة من السيستم">
        <Bars rows={a.tools.map((t) => ({ key: t.key, label: t.label_ar, value: t.count, color: COLOR.b }))} empty="مستخدمش أدوات في الفترة دي." />
      </Panel>
    </Section>
  )
}

function Team({ d }: { d: Insights }) {
  const t = d.team
  const seen: Series[] = [
    { key: 'attended', label: 'حضر', color: COLOR.a, area: true },
    { key: 'no_show', label: 'محضرش', color: COLOR.c },
  ]
  return (
    <Section id="team" title="الفريق والخدمة" note="الطلبات، المعاينات، الدعم الفني والعروض.">
      <div className="grid grid-cols-2 content-start gap-3 sm:grid-cols-3 lg:col-span-5">
        <Figure label="طلبات مفتوحة" value={t.open_requests} />
        <Figure label="عدّت ميعادها" value={<span className={t.late_requests ? 'text-late-text' : ''}>{t.late_requests}</span>} hint="محدش استلمها" />
        <Figure label="وقت الاستلام" value={minutes(t.median_claim_min)} hint="المعتاد" />
        <Figure label="اتقفلت" value={t.closed} hint={`${t.agreed} اتفقنا`} />
        <Figure label="الدعم الفني" value={t.support_threads} hint={t.support_waiting ? `${t.support_waiting} مستني رد` : 'مفيش حد مستني'} />
        <Figure label="أول رد في الدعم" value={minutes(t.support_first_reply_min)} hint="المعتاد" />
        <Figure label="عروض اتبعتت" value={t.offers_sent} hint={`${t.offer_recipients} عميل · ${t.offer_clicks} فتحوه`} />
        <Figure label="تذكيرات متأخرة" value={<span className={t.overdue_reminders ? 'text-warn-text' : ''}>{t.overdue_reminders}</span>} />
        <Figure label="فتح العروض" value={t.offer_recipients ? `${Math.round((t.offer_clicks / t.offer_recipients) * 100)}%` : '—'} />
      </div>
      <Panel className="lg:col-span-7" title="المعاينات: حضر ولا محضرش" legend={<Legend items={seen} />} table={<DayTable days={t.viewings} series={seen} />}>
        <DayChart days={t.viewings} series={seen} height={200} label="المعاينات اللي حضرها العملاء واللي محضروهاش يوم بيوم" />
      </Panel>
      <Panel className="lg:col-span-12" title="أكتر الفريق قفلاً للطلبات" note={<Link to="/performance" className="text-bronze hover:underline">التفاصيل في أداء الفريق</Link>}>
        <Bars rows={t.leaders.map((l) => ({ key: l.key, label: l.label_ar, value: l.count }))} empty="محدش قفل طلبات في الفترة دي." labelWidth="24%" />
      </Panel>
    </Section>
  )
}
