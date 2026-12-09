// The dashboard's frame: the menu on the right (start), the page beside it. On a phone or tablet the menu folds into
// a bar with a button. Signed out → the sign-in page; a temporary password → "choose your password" first.
// Sections still to come are listed, marked "قريبًا", so the team sees the whole dashboard from day one.
// "الطلبات" carries the number waiting for someone, "الدعم الفني" the chats waiting for a reply, "تذكيراتي" the member's reminders due today or late (asked every
// 30 seconds, and at once after a reminder changes).
import { useEffect, useMemo, useState } from 'react'
import { Navigate, NavLink, Outlet, useLocation } from 'react-router'

import { Icon, type IconName } from '@/components/ui/Icon'
import { Logo } from '@/components/ui/Logo'
import { offersApi, pricesApi, remindersApi, requestsApi, supportDeskApi } from '@/lib/api'
import { cx } from '@/lib/cx'

import { OFFERS_CHANGED } from './offers/events'
import { PRICES_CHANGED } from './prices/events'
import { REMINDERS_CHANGED } from './reminders/events'
import { SUPPORT_CHANGED } from './support/events'
import { ROLE_AR } from './roles'
import { useStaffSession } from './useStaffSession'

type Item = { to: string; label: string; icon: IconName; soon?: boolean; badge?: number; badgeAr?: string }

const WORK: Item[] = [
  { to: '/', label: 'الرئيسية', icon: 'home' },
  { to: '/requests', label: 'الطلبات', icon: 'inbox' },
  { to: '/support', label: 'الدعم الفني', icon: 'headset' },
  { to: '/viewings', label: 'المعاينات', icon: 'calendar' },
  { to: '/reminders', label: 'تذكيراتي', icon: 'bell' },
  { to: '/customers', label: 'العملاء', icon: 'users' },
  { to: '/leads', label: 'الأقرب للشراء', icon: 'target' },
  { to: '/units', label: 'الوحدات', icon: 'building' },
  { to: '/prices', label: 'الأسعار', icon: 'tag' },
  { to: '/offers', label: 'العروض', icon: 'megaphone' },
]
const ADMIN: Item[] = [
  { to: '/insights', label: 'المؤشرات', icon: 'pulse' },
  { to: '/lead-model', label: 'موديل التقييم', icon: 'model' },
  { to: '/projects', label: 'المشاريع', icon: 'folder' },
  { to: '/team', label: 'الموظفين', icon: 'users' },
  { to: '/performance', label: 'أداء الفريق', icon: 'chart' },
  { to: '/docs', label: 'المستندات', icon: 'file' },
]

const COUNTS_EVERY_MS = 30_000
const SUPPORT_EVERY_MS = 15_000 // a customer is waiting in a live chat

/** How many requests wait for someone (0 while signed out or with a temporary password). */
function useWaiting(active: boolean): number {
  const { auth } = useStaffSession()
  const api = useMemo(() => requestsApi(auth.client), [auth.client])
  const [waiting, setWaiting] = useState(0)
  useEffect(() => {
    if (!active) return
    const ctrl = new AbortController()
    const load = () => api.counts(ctrl.signal).then((c) => setWaiting(c.waiting)).catch(() => {})
    void load()
    const timer = setInterval(() => void load(), COUNTS_EVERY_MS)
    return () => (ctrl.abort(), clearInterval(timer))
  }, [api, active])
  return active ? waiting : 0
}

/** Support chats waiting for a reply from the team. */
function useSupportWaiting(active: boolean): number {
  const { auth } = useStaffSession()
  const api = useMemo(() => supportDeskApi(auth.client), [auth.client])
  const [waiting, setWaiting] = useState(0)
  useEffect(() => {
    if (!active) return
    const ctrl = new AbortController()
    const load = () => api.waiting(ctrl.signal).then(setWaiting).catch(() => {})
    void load()
    const timer = setInterval(() => void load(), SUPPORT_EVERY_MS)
    window.addEventListener(SUPPORT_CHANGED, load)
    return () => (ctrl.abort(), clearInterval(timer), window.removeEventListener(SUPPORT_CHANGED, load))
  }, [api, active])
  return active ? waiting : 0
}

/** How many of my reminders are due today or late. */
function useDueNow(active: boolean): number {
  const { auth } = useStaffSession()
  const api = useMemo(() => remindersApi(auth.client), [auth.client])
  const [due, setDue] = useState(0)
  useEffect(() => {
    if (!active) return
    const ctrl = new AbortController()
    const load = () => api.agenda(ctrl.signal).then((a) => setDue(a.due_now)).catch(() => {})
    void load()
    const timer = setInterval(() => void load(), COUNTS_EVERY_MS)
    window.addEventListener(REMINDERS_CHANGED, load)
    return () => (ctrl.abort(), clearInterval(timer), window.removeEventListener(REMINDERS_CHANGED, load))
  }, [api, active])
  return active ? due : 0
}

/** Price changes and offers waiting for an admin (counted for admins only: they are the ones who approve). */
function useWaitingForAdmin(active: boolean): { prices: number; offers: number } {
  const { auth } = useStaffSession()
  const prices = useMemo(() => pricesApi(auth.client), [auth.client])
  const offers = useMemo(() => offersApi(auth.client), [auth.client])
  const [waiting, setWaiting] = useState({ prices: 0, offers: 0 })
  useEffect(() => {
    if (!active) return
    const ctrl = new AbortController()
    const load = () =>
      Promise.all([prices.counts(ctrl.signal), offers.counts(ctrl.signal)])
        .then(([p, o]) => setWaiting({ prices: p.pending, offers: o.pending }))
        .catch(() => {})
    void load()
    const timer = setInterval(() => void load(), COUNTS_EVERY_MS)
    window.addEventListener(PRICES_CHANGED, load)
    window.addEventListener(OFFERS_CHANGED, load)
    return () => (ctrl.abort(), clearInterval(timer), window.removeEventListener(PRICES_CHANGED, load), window.removeEventListener(OFFERS_CHANGED, load))
  }, [prices, offers, active])
  return active ? waiting : { prices: 0, offers: 0 }
}

export function Shell() {
  const { status, me, signOut } = useStaffSession()
  const live = status === 'signed-in' && !!me && !me.must_change_password
  const waiting = useWaiting(live)
  const dueNow = useDueNow(live)
  const support = useSupportWaiting(live)
  const forAdmin = useWaitingForAdmin(live && me?.role === 'admin')
  const { pathname } = useLocation()
  const [openOn, setOpenOn] = useState<string | null>(null) // the menu folds by itself once another page opens
  const open = openOn === pathname

  if (status === 'loading') return <div aria-busy className="min-h-dvh" />
  if (status === 'signed-out' || !me) return <Navigate to="/login" replace />
  if (me.must_change_password) return <Navigate to="/first-password" replace />

  const menu = (
    <nav aria-label="أقسام اللوحة" className="flex flex-1 flex-col gap-6 overflow-y-auto">
      <Group items={WORK.map((item) => (item.to === '/requests' ? { ...item, badge: waiting } : item.to === '/support' ? { ...item, badge: support, badgeAr: 'مستنية رد' } : item.to === '/reminders' ? { ...item, badge: dueNow, badgeAr: 'عليك النهارده' } : item.to === '/prices' ? { ...item, badge: forAdmin.prices, badgeAr: 'مستني موافقتك' } : item.to === '/offers' ? { ...item, badge: forAdmin.offers, badgeAr: 'مستني موافقتك' } : item))} />
      {me.role === 'admin' && <Group title="الإدارة" items={ADMIN} />}
    </nav>
  )
  return (
    <div className="min-h-dvh lg:flex">
      <aside className="sticky top-0 hidden h-dvh w-[264px] shrink-0 flex-col border-e border-line bg-[#0D0C0A] px-4 py-5 lg:flex">
        <Brand />
        <div className="mt-7 flex flex-1 flex-col">{menu}</div>
        <Me name={me.full_name} role={ROLE_AR[me.role]} onSignOut={() => void signOut()} />
      </aside>

      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-line bg-ink/90 px-4 py-3 backdrop-blur lg:hidden">
        <Brand />
        <button type="button" aria-label="القايمة" aria-expanded={open} onClick={() => setOpenOn(open ? null : pathname)} className="grid size-10 cursor-pointer place-items-center rounded-xl border border-line-strong">
          <Icon name={open ? 'close' : 'menu'} />
        </button>
      </header>
      {open && (
        <div className="fixed inset-x-0 top-[65px] bottom-0 z-20 flex flex-col bg-ink px-4 py-5 lg:hidden">
          {menu}
          <Me name={me.full_name} role={ROLE_AR[me.role]} onSignOut={() => void signOut()} />
        </div>
      )}

      <main className="min-w-0 flex-1 px-4 py-6 sm:px-8 lg:px-10 lg:py-9">
        <Outlet />
      </main>
    </div>
  )
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-2">
      <Logo size={34} />
      <div className="leading-tight">
        <p className="font-kufi text-lg font-bold">دليل</p>
        <p className="text-[11.5px] text-muted">لوحة الفريق</p>
      </div>
    </div>
  )
}

function Group({ title, items }: { title?: string; items: Item[] }) {
  return (
    <div>
      {title && <p className="mb-2 px-3 text-[11.5px] font-medium tracking-wide text-faint">{title}</p>}
      <ul className="flex flex-col gap-1">
        {items.map((item) => (
          <li key={item.to}>
            {item.soon ? (
              <span aria-disabled className="flex h-10 items-center gap-3 rounded-xl px-3 text-[14.5px] text-faint">
                <Icon name={item.icon} size={18} />
                {item.label}
                <span className="ms-auto rounded-md bg-cream/6 px-1.5 py-0.5 text-[10.5px]">قريبًا</span>
              </span>
            ) : (
              <NavLink
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  cx(
                    'flex h-10 items-center gap-3 rounded-xl px-3 text-[14.5px] transition',
                    isActive ? 'bg-bronze/12 text-bronze' : 'text-soft hover:bg-cream/5 hover:text-cream',
                  )
                }
              >
                <Icon name={item.icon} size={18} />
                {item.label}
                {!!item.badge && (
                  <span aria-label={`${item.badge} ${item.badgeAr ?? 'مستني'}`} className="ms-auto min-w-6 rounded-full bg-bronze px-1.5 text-center text-[11.5px] font-semibold text-on-bronze">
                    {item.badge}
                  </span>
                )}
              </NavLink>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}

function Me({ name, role, onSignOut }: { name: string; role: string; onSignOut: () => void }) {
  return (
    <div className="mt-6 border-t border-line pt-4">
      <div className="flex items-center gap-3 px-2">
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-bronze/15 font-semibold text-bronze">{name.trim().charAt(0)}</span>
        <div className="min-w-0">
          <p className="truncate text-sm font-medium">{name}</p>
          <p className="text-[12px] text-muted">{role}</p>
        </div>
      </div>
      <div className="mt-3 flex gap-1">
        <NavLink to="/password" className="flex h-9 flex-1 items-center justify-center gap-1.5 rounded-lg text-[13px] text-soft hover:bg-cream/5">
          <Icon name="key" size={15} />
          الباسورد
        </NavLink>
        <button type="button" onClick={onSignOut} className="flex h-9 flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-lg text-[13px] text-soft hover:bg-cream/5">
          <Icon name="logout" size={15} />
          خروج
        </button>
      </div>
    </div>
  )
}
