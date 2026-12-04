// The dashboard's first page: a greeting, "متابعاتك" (my reminders: late, today, the next 7 days — postponed or
// done right here), and what each section does (the rest arrive in the next batches).
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router'

import { Icon, type IconName } from '@/components/ui/Icon'
import { remindersApi, type Agenda, type RemindersApi } from '@/lib/api'

import { REMINDERS_CHANGED } from './reminders/events'
import { ReminderItem } from './reminders/ReminderItem'

import { ROLE_AR } from './roles'
import { useStaffSession } from './useStaffSession'

const SECTIONS: { icon: IconName; title: string; text: string; to?: string; admin?: boolean }[] = [
  { icon: 'inbox', title: 'الطلبات', text: 'اللي دليل حوّله للفريق: تستلمه، تكلم العميل، وتقفله برد.', to: '/requests' },
  { icon: 'calendar', title: 'المعاينات', text: 'معاينات النهارده والجاية، وحضر ولا محضرش.', to: '/viewings' },
  { icon: 'users', title: 'العملاء', text: 'كل عميل: بيدوّر على إيه، عجبه إيه، معاينات، ومتابعاته.', to: '/customers' },
  { icon: 'bell', title: 'تذكيراتي', text: 'متابعاتك في نتيجة شهر: تضيف، تأجل كذا مرة، وتقفل.', to: '/reminders' },
  { icon: 'building', title: 'الوحدات', text: 'إضافة وحدة بصورها وتعديلها، وتغيير حالتها.', to: '/units' },
  { icon: 'tag', title: 'الأسعار', text: 'تعديل وتجديد الأسعار، ومبتنزلش غير بموافقة الأدمن.', to: '/prices' },
  { icon: 'megaphone', to: '/offers', title: 'العروض', text: 'عرض يتبعت لكل العملاء الموافقين على الرسايل.' },
  { icon: 'users', title: 'الموظفين', text: 'إضافة موظف، باسورد جديد لو نسي، إيقاف ومسح.', to: '/team', admin: true },
]

export function HomePage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => remindersApi(auth.client), [auth.client])
  if (!me) return null
  const sections = SECTIONS.filter((s) => !s.admin || me.role === 'admin')
  return (
    <div className="mx-auto max-w-[1100px]">
      <section className="relative animate-rise overflow-hidden rounded-3xl border border-line bg-card px-6 py-8 sm:px-9 sm:py-10">
        <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(80%_120%_at_10%_0%,rgb(212_162_108/0.14),transparent_60%)]" />
        <p className="relative text-[13px] font-medium text-bronze">{ROLE_AR[me.role]}</p>
        <h1 className="relative mt-2 font-kufi text-[28px] font-bold sm:text-[34px]">أهلًا يا {me.full_name.split(' ')[0]}</h1>
        <p className="relative mt-2 max-w-xl text-[15px] leading-7 text-soft">
          من هنا الفريق بيتابع اللي دليل بيحوّله، والمعاينات، والعملاء، والوحدات. الأقسام بتتفتح واحد ورا التاني.
        </p>
      </section>

      <Followups api={api} />

      <div className="mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {sections.map((s, i) => {
          const body = (
            <>
              <span className="flex items-center justify-between">
                <span className="grid size-10 place-items-center rounded-xl border border-bronze/30 bg-bronze/10 text-bronze">
                  <Icon name={s.icon} size={19} />
                </span>
                {!s.to && <span className="rounded-md bg-cream/6 px-2 py-0.5 text-[11px] text-faint">قريبًا</span>}
              </span>
              <span className="mt-4 block text-[16.5px] font-semibold">{s.title}</span>
              <span className="mt-1.5 block text-sm leading-6 text-muted">{s.text}</span>
            </>
          )
          const look = 'animate-rise rounded-2xl border border-line bg-card p-5'
          return s.to ? (
            <Link key={s.title} to={s.to} style={{ animationDelay: `${80 + i * 50}ms` }} className={`${look} transition hover:-translate-y-0.5 hover:border-bronze/40`}>
              {body}
            </Link>
          ) : (
            <div key={s.title} style={{ animationDelay: `${80 + i * 50}ms` }} className={`${look} opacity-80`}>
              {body}
            </div>
          )
        })}
      </div>
    </div>
  )
}

/** "متابعاتك": what's late, what's today, and what's in the next 7 days. */
function Followups({ api }: { api: RemindersApi }) {
  const [agenda, setAgenda] = useState<Agenda | null>(null)
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const ctrl = new AbortController()
    api.agenda(ctrl.signal).then(setAgenda).catch(() => {})
    return () => ctrl.abort()
  }, [api, tick])
  useEffect(() => {
    const again = () => setTick((n) => n + 1)
    window.addEventListener(REMINDERS_CHANGED, again)
    return () => window.removeEventListener(REMINDERS_CHANGED, again)
  }, [])
  if (!agenda) return null
  const groups = [
    { key: 'late', title: 'فات ميعادها', items: agenda.late },
    { key: 'today', title: 'النهارده', items: agenda.today },
    { key: 'soon', title: 'الأيام الجاية', items: agenda.soon },
  ].filter((g) => g.items.length)
  return (
    <section aria-label="متابعاتك" className="mt-8 animate-rise rounded-2xl border border-line bg-card p-5 sm:p-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">متابعاتك</h2>
          <p className="mt-0.5 text-[13px] text-muted">{agenda.due_now ? `${agenda.due_now} عليك النهارده` : 'مفيش حاجة عليك النهارده'}</p>
        </div>
        <Link to="/reminders" className="text-sm text-bronze hover:underline">
          النتيجة كلها
        </Link>
      </div>
      {groups.length === 0 ? (
        <p className="mt-4 rounded-xl border border-dashed border-line-strong px-4 py-6 text-center text-sm text-muted">مفيش متابعات في الأسبوع ده. تقدر تحط واحدة من صفحة أي عميل.</p>
      ) : (
        <div className="mt-4 grid gap-5 lg:grid-cols-3">
          {groups.map((g) => (
            <div key={g.key}>
              <h3 className={g.key === 'late' ? 'text-sm font-semibold text-late-text' : 'text-sm font-semibold text-soft'}>
                {g.title} <span className="font-normal text-faint">({g.items.length})</span>
              </h3>
              <ul className="mt-2 flex flex-col gap-2">
                {g.items.map((r) => (
                  <ReminderItem key={r.id} reminder={r} api={api} showDay={g.key !== 'today'} onChanged={() => setTick((n) => n + 1)} />
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
