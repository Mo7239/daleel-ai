// The conversations: "محادثة جديدة" and the list, grouped by day. A side column on wide screens; a drawer on phones.
import { useState } from 'react'
import { Link } from 'react-router'

import { Icon } from '@/components/ui/Icon'
import type { ConversationRow } from '@/lib/api'
import { cx } from '@/lib/cx'

import { grouped, shortTime } from './time'

type SidebarProps = {
  rows: ConversationRow[] | null // null = still loading
  activeId: string | null
  onNavigate?: () => void // phones: close the drawer after a choice
  failed?: boolean // the list couldn't be loaded (the chat is down): say so — never "no conversations yet"
  onRetry?: () => void
}

export function Sidebar({ rows, activeId, onNavigate, failed = false, onRetry }: SidebarProps) {
  const [now] = useState(() => new Date()) // the day groups are relative to when the page opened
  return (
    <nav aria-label="المحادثات" className="flex h-full flex-col">
      <Link
        to="/chat"
        onClick={onNavigate}
        className="mx-4 mt-4 mb-2 flex h-11 items-center justify-center gap-2 rounded-xl bg-linear-to-b from-bronze to-bronze-deep font-semibold text-on-bronze"
      >
        <Icon name="plus" />
        محادثة جديدة
      </Link>
      <div className="min-h-0 flex-1 overflow-y-auto pb-4">
        {failed && (
          <div role="alert" className="px-5 py-4 text-sm text-soft">
            مقدرناش نجيب محادثاتك دلوقتي، هي محفوظة.
            {onRetry && (
              <button type="button" onClick={onRetry} className="ms-1 cursor-pointer text-bronze hover:underline">
                حاول تاني
              </button>
            )}
          </div>
        )}
        {!failed && rows === null && <p className="px-5 py-4 text-sm text-faint">بنجيب محادثاتك…</p>}
        {!failed && rows?.length === 0 && <p className="px-5 py-4 text-sm text-faint">لسه مفيش محادثات.</p>}
        {rows &&
          grouped(rows, now).map(([group, items]) => (
            <section key={group}>
              <h3 className="px-5 pt-4 pb-1.5 text-xs font-medium text-faint">{group}</h3>
              <ul>
                {items.map((row) => (
                  <li key={row.id}>
                    <Link
                      to={`/chat/${row.id}`}
                      onClick={onNavigate}
                      aria-current={row.id === activeId ? 'page' : undefined}
                      className={cx(
                        'mx-2.5 my-0.5 block rounded-[11px] px-3 py-2.5 text-sm',
                        row.id === activeId ? 'bg-surface text-cream' : 'text-soft hover:bg-cream/5',
                      )}
                    >
                      <span className="block truncate">{row.title}</span>
                      <span className="mt-0.5 block text-[11.5px] text-faint">{shortTime(row.last_message_at, now)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
      </div>
    </nav>
  )
}
