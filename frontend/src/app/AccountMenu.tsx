// The signed-in customer's corner of the header: their initial (and name on wide screens) opens a short menu —
// حجوزاتي, المفضلة, طلباتي, بياناتي, and خروج. Closes on a choice, a click outside, or Escape (focus goes back to the button).
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router'

import { Icon, type IconName } from '@/components/ui/Icon'
import type { Customer } from '@/lib/api'

const ITEMS: { to: string; label: string; icon: IconName }[] = [
  { to: '/me/viewings', label: 'حجوزاتي', icon: 'calendar' },
  { to: '/me/favorites', label: 'المفضلة', icon: 'heart' },
  { to: '/me/requests', label: 'طلباتي', icon: 'chat' },
  { to: '/me/account', label: 'بياناتي', icon: 'user' },
]

/** Input: who is signed in, and how to sign out. */
export function AccountMenu({ customer, onSignOut }: { customer: Customer; onSignOut: () => Promise<void> }) {
  const [open, setOpen] = useState(false)
  const [leaving, setLeaving] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const { pathname } = useLocation()
  const [seenPath, setSeenPath] = useState(pathname)
  if (seenPath !== pathname) {
    setSeenPath(pathname) // moved to another page: the menu closes
    setOpen(false)
  }

  useEffect(() => {
    if (!open) return
    const outside = (e: PointerEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false)
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false)
        button.current?.focus()
      }
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  return (
    <div ref={box} className="relative">
      <button
        ref={button}
        type="button"
        aria-expanded={open}
        aria-controls="account-menu"
        aria-label={`حسابك يا ${customer.first_name}`}
        onClick={() => setOpen((o) => !o)}
        className="flex cursor-pointer items-center gap-2.5 rounded-full py-1 ps-1 pe-1 text-sm text-soft hover:text-cream sm:pe-3"
      >
        <span
          aria-hidden
          className="grid size-9 place-items-center rounded-full border border-line-strong bg-linear-to-br from-graphite-deep to-surface font-semibold text-bronze"
        >
          {customer.first_name.charAt(0)}
        </span>
        <span className="hidden sm:inline">أهلًا يا {customer.first_name}</span>
        <Icon name="chevronDown" size={14} className="hidden sm:block" />
      </button>

      {open && (
        <nav
          id="account-menu"
          aria-label="حسابك"
          className="absolute end-0 top-[calc(100%+8px)] z-40 w-56 overflow-hidden rounded-2xl border border-line-strong bg-card p-1.5 shadow-[0_24px_60px_-20px_rgb(0_0_0/0.8)]"
        >
          {ITEMS.map((item) => (
            <Link
              key={item.to}
              to={item.to}
              aria-current={pathname === item.to ? 'page' : undefined}
              className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-[14.5px] text-soft hover:bg-cream/6 hover:text-cream aria-[current=page]:bg-surface aria-[current=page]:text-cream"
            >
              <Icon name={item.icon} size={17} className="text-bronze" />
              {item.label}
            </Link>
          ))}
          <div className="my-1.5 border-t border-line" />
          <button
            type="button"
            disabled={leaving}
            onClick={() => {
              setLeaving(true)
              onSignOut().finally(() => setLeaving(false))
            }}
            className="flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 text-[14.5px] text-soft hover:bg-cream/6 hover:text-cream disabled:opacity-55"
          >
            <Icon name="logout" size={17} className="text-faint" />
            خروج
          </button>
        </nav>
      )}
    </div>
  )
}
