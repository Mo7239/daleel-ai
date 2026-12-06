// The frame of every customer page (not the login pages): the header with the logo, the sections that exist
// so far ("الدعم الفني" with a dot while a team reply is unread), and who is signed in (their menu: حجوزاتي,
// المفضلة, طلباتي, خروج). It also keeps the hearts (المفضلة)
// in step on every page under it, and records what a signed-in customer browses (TrackerProvider).
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, Outlet, useLocation } from 'react-router'

import { SUPPORT_SEEN } from '@/components/support/MessageBox'
import { Logo } from '@/components/ui/Logo'
import { claimGuestChat, hasGuestChat } from '@/features/chat/guestClaim'
import { chatApi, supportApi, type ApiClient } from '@/lib/api'
import { cx } from '@/lib/cx'

import { AccountMenu } from './AccountMenu'
import { FavoritesProvider } from './FavoritesProvider'
import { TrackerProvider } from './TrackerProvider'
import { useSession } from './useSession'

const UNREAD_EVERY_MS = 30_000

/** The team's support replies the customer hasn't seen (0 for a visitor). */
function useSupportUnread(active: boolean, client: ApiClient): number {
  const api = useMemo(() => supportApi(client), [client])
  const [unread, setUnread] = useState(0)
  useEffect(() => {
    if (!active) return
    const ctrl = new AbortController()
    const load = () => api.unread(ctrl.signal).then(setUnread).catch(() => {})
    void load()
    const timer = setInterval(() => void load(), UNREAD_EVERY_MS)
    window.addEventListener(SUPPORT_SEEN, load)
    return () => (ctrl.abort(), clearInterval(timer), window.removeEventListener(SUPPORT_SEEN, load))
  }, [api, active])
  return active ? unread : 0
}

/** The header's sections, in order (batch R1: الوحدات · إيجار · أراضي · اسأل دليل · الدعم الفني; M1: + المشاريع). On phones they
 *  take their own row under the logo, each with its short word ("اسأل", "الدعم"). */
/** What a page may tell the header (useOutletContext): "this page belongs to إيجار" — a flat for rent's page lives at
 *  /units/RH-001 like every unit, so its address alone can't say. Kept per address: it never outlives the page. */
export type ShellContext = { setSection: (path: string, to: string | null) => void }

const SECTIONS: { to: string; short: string; rest?: string; match: (path: string) => boolean }[] = [
  { to: '/units', short: 'الوحدات', match: (p) => p.startsWith('/units') },
  { to: '/rent', short: 'إيجار', match: (p) => p.startsWith('/rent') },
  { to: '/lands', short: 'أراضي', match: (p) => p.startsWith('/lands') },
  { to: '/projects', short: 'المشاريع', match: (p) => p.startsWith('/projects') },
  { to: '/chat', short: 'اسأل', rest: ' دليل', match: (p) => p.startsWith('/chat') },
  { to: '/support', short: 'الدعم', rest: ' الفني', match: (p) => p.startsWith('/support') },
]

export function AppShell() {
  const { status, customer, signOut, auth } = useSession()
  const { pathname } = useLocation()
  const unread = useSupportUnread(status === 'signed-in', auth.client)
  const [chosen, setChosen] = useState<{ path: string; to: string | null } | null>(null)
  const override = chosen?.path === pathname ? chosen.to : null
  const header = useRef<HTMLElement>(null)
  // the header's real height (one row, or two on phones) for the full-screen pages under it (chat, support)
  useEffect(() => {
    const el = header.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const write = () => document.documentElement.style.setProperty('--header-h', `${el.offsetHeight}px`)
    write()
    const watch = new ResizeObserver(write)
    watch.observe(el)
    return () => watch.disconnect()
  }, [])
  const context = useMemo<ShellContext>(() => ({ setSection: (path, to) => setChosen({ path, to }) }), [])

  // signed in after asking Daleel as a visitor (from any page): that conversation moves to the account
  useEffect(() => {
    if (status === 'signed-in' && hasGuestChat()) void claimGuestChat(chatApi(auth.client))
  }, [status, auth.client])

  return (
    <div className="min-h-dvh">
      <header ref={header} className="sticky top-0 z-30 border-b border-line bg-ink/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-x-3 gap-y-1 px-4 pt-2.5 pb-1.5 sm:h-[72px] sm:flex-nowrap sm:gap-6 sm:px-8 sm:py-0 lg:gap-9 lg:px-12">
          <Link to="/" className="flex items-center gap-2.5" aria-label="دليل، الصفحة الرئيسية">
            <Logo size={38} />
            <span className="hidden font-kufi text-2xl font-bold sm:inline">دليل</span>
          </Link>

          <nav aria-label="أقسام الموقع" className="order-last -mx-1 flex w-[calc(100%+0.5rem)] min-w-0 gap-0.5 overflow-x-auto px-1 [scrollbar-width:none] sm:order-none sm:w-auto sm:gap-1.5">
            {SECTIONS.map((s) => {
              const on = override ? s.to === override : s.match(pathname)
              const support = s.to === '/support'
              return (
                <Link
                  key={s.to}
                  to={s.to}
                  className={cx(
                    'relative shrink-0 rounded-[10px] px-2.5 py-2 text-[14.5px] whitespace-nowrap transition sm:px-4 sm:text-[15px]',
                    on ? 'bg-surface text-cream' : 'text-muted hover:text-cream',
                  )}
                  aria-current={on ? 'page' : undefined}
                  aria-label={support && unread ? `الدعم الفني، فيه ${unread === 1 ? 'رد جديد' : `${unread} ردود جديدة`}` : undefined}
                >
                  {s.short}
                  {s.rest && <span className="hidden sm:inline">{s.rest}</span>}
                  {support && !!unread && <span aria-hidden className="absolute top-1.5 end-1 size-2 rounded-full bg-bronze" />}
                </Link>
              )
            })}
          </nav>

          <div className="ms-auto flex items-center gap-3 text-sm">
            {status === 'signed-in' && customer && <AccountMenu customer={customer} onSignOut={signOut} />}
            {status === 'guest' && (
              <>
                <Link to="/login" className="rounded-[10px] px-2 py-2 whitespace-nowrap text-soft hover:text-cream sm:px-3">
                  دخول
                </Link>
                <Link
                  to="/register"
                  className="rounded-[10px] bg-linear-to-b from-bronze to-bronze-deep px-3 py-2 font-semibold whitespace-nowrap text-on-bronze sm:px-4"
                >
                  حساب جديد
                </Link>
              </>
            )}
          </div>
        </div>
      </header>
      <TrackerProvider>
        <FavoritesProvider>
          <Outlet context={context} />
        </FavoritesProvider>
      </TrackerProvider>
    </div>
  )
}
