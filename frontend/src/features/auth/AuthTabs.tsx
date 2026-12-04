import { NavLink, useLocation } from 'react-router'

import { cx } from '@/lib/cx'

/** "دخول | حساب جديد" above the login and register forms. Keeps `from` so signing in still returns there. */
export function AuthTabs() {
  const { state } = useLocation()
  const tab = ({ isActive }: { isActive: boolean }) =>
    cx(
      'flex h-11 flex-1 items-center justify-center rounded-xl text-[15px] font-semibold transition',
      isActive ? 'bg-cream/8 text-cream' : 'text-muted hover:text-cream',
    )
  return (
    <nav aria-label="دخول أو حساب جديد" className="mb-9 flex gap-1.5 rounded-2xl border border-cream/8 bg-cream/4 p-1.5">
      <NavLink to="/login" state={state} replace className={tab}>
        دخول
      </NavLink>
      <NavLink to="/register" state={state} replace className={tab}>
        حساب جديد
      </NavLink>
    </nav>
  )
}