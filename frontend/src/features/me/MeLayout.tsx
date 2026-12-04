// The customer's own pages under one heading, with tabs to move between them: حجوزاتي · المفضلة · طلباتي · بياناتي.
// A visitor goes to the login page and comes back to the same tab.
import { Navigate, NavLink, Outlet, useLocation } from 'react-router'

import { useSession } from '@/app/useSession'
import { Icon, type IconName } from '@/components/ui/Icon'
import { cx } from '@/lib/cx'

const TABS: { to: string; label: string; icon: IconName }[] = [
  { to: '/me/viewings', label: 'حجوزاتي', icon: 'calendar' },
  { to: '/me/favorites', label: 'المفضلة', icon: 'heart' },
  { to: '/me/requests', label: 'طلباتي', icon: 'chat' },
  { to: '/me/account', label: 'بياناتي', icon: 'user' },
]

export function MeLayout() {
  const { status } = useSession()
  const location = useLocation()
  if (status === 'loading') return <main className="min-h-[60vh]" />
  if (status === 'guest') return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return (
    <main className="mx-auto max-w-[1100px] px-4 pt-7 pb-16 sm:px-8 sm:pt-10">
      <nav aria-label="حسابك" className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-1">
        {TABS.map((tab) => (
          <NavLink
            key={tab.to}
            to={tab.to}
            className={({ isActive }) =>
              cx(
                'flex h-11 shrink-0 items-center gap-2 rounded-xl border px-4 text-[15px] transition',
                isActive ? 'border-bronze/45 bg-bronze/10 text-cream' : 'border-line text-muted hover:text-cream',
              )
            }
          >
            <Icon name={tab.icon} size={17} className="text-bronze" />
            {tab.label}
          </NavLink>
        ))}
      </nav>
      <Outlet />
    </main>
  )
}
