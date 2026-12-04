// The conversations list: grouped like ChatGPT (النهارده / امبارح / الأسبوع ده / أقدم), each with a short time.
import type { ConversationRow } from '@/lib/api'

const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']
export const GROUPS = ['النهارده', 'امبارح', 'الأسبوع ده', 'أقدم'] as const
export type Group = (typeof GROUPS)[number]

const dayStart = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()

/** Input: when the conversation last moved, and now. Output: its group. */
export function groupOf(iso: string | null, now: Date): Group {
  if (!iso) return 'أقدم'
  const days = Math.round((dayStart(now) - dayStart(new Date(iso))) / 86_400_000)
  return days <= 0 ? 'النهارده' : days === 1 ? 'امبارح' : days < 7 ? 'الأسبوع ده' : 'أقدم'
}

/** "10:42" today, "5 ديسمبر" before. */
export function shortTime(iso: string | null, now: Date): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (dayStart(d) === dayStart(now)) return `${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
  return `${d.getDate()} ${MONTHS[d.getMonth()] ?? ''}`
}

/** The rows in their groups, in the order of GROUPS (empty groups left out). */
export function grouped(rows: ConversationRow[], now: Date): [Group, ConversationRow[]][] {
  const by = new Map<Group, ConversationRow[]>()
  for (const row of rows) {
    const g = groupOf(row.last_message_at, now)
    by.set(g, [...(by.get(g) ?? []), row])
  }
  return GROUPS.filter((g) => by.has(g)).map((g) => [g, by.get(g) ?? []])
}
