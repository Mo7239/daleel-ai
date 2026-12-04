// Cairo dates and times for reminders, whatever the computer's own time zone. The API takes a Cairo time without
// an offset ("2026-11-27T16:00") and answers with one ("2026-11-27T16:00:00+02:00").
const CAIRO = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Africa/Cairo',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

/** Output: a moment as Cairo's calendar day and clock ("2026-11-26", "14:05"). */
export function cairo(at: Date = new Date()): { day: string; time: string } {
  const p = Object.fromEntries(CAIRO.formatToParts(at).map((x) => [x.type, x.value]))
  return { day: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}` }
}

/** "2026-11-26" + n days (month and year ends handled). */
export function addDays(day: string, n: number): string {
  const [y, m, d] = ymd(day)
  return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10)
}

/** The day and the clock of an API time ("2026-11-27T16:00:00+02:00" → "2026-11-27", "16:00"). */
export function partsOf(iso: string): { day: string; time: string } {
  return { day: iso.slice(0, 10), time: iso.slice(11, 16) }
}

export const at = (day: string, time: string) => `${day}T${time}`

/** "2026-11-26" → [2026, 11, 26]. */
function ymd(day: string): [number, number, number] {
  const [y = 1970, m = 1, d = 1] = day.split('-').map(Number)
  return [y, m, d]
}

export type PostponeChoice = { key: string; label: string; to: string }

/** The quick "أجّل" choices for a reminder due at `dueIso`: an hour from now, then tomorrow / in two days / next week
 *  at the same hour it had. */
export function postponeChoices(dueIso: string, now: Date = new Date()): PostponeChoice[] {
  const { time } = partsOf(dueIso)
  const later = cairo(new Date(now.getTime() + 60 * 60 * 1000))
  const today = cairo(now).day
  return [
    { key: 'hour', label: 'بعد ساعة', to: at(later.day, later.time) },
    { key: 'tomorrow', label: 'بكرة نفس الميعاد', to: at(addDays(today, 1), time) },
    { key: 'two', label: 'بعد يومين', to: at(addDays(today, 2), time) },
    { key: 'week', label: 'الأسبوع الجاي', to: at(addDays(today, 7), time) },
  ]
}

const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']
export const WEEKDAYS = ['السبت', 'الحد', 'الاتنين', 'التلات', 'الأربع', 'الخميس', 'الجمعة'] // the week starts on Saturday

/** "2026-11-01" → "نوفمبر 2026". */
export function monthLabel(first: string): string {
  const [y, m] = ymd(first)
  return `${MONTHS[m - 1] ?? ''} ${y}`
}

/** "2026-11-26" → "26 نوفمبر". */
export function dayLabel(day: string): string {
  const [, m, d] = ymd(day)
  return `${d} ${MONTHS[m - 1] ?? ''}`
}

/** The month's first day moved by n months ("2026-11-01", 2 → "2027-01-01"). */
export function addMonths(first: string, n: number): string {
  const [y, m] = ymd(first)
  return new Date(Date.UTC(y, m - 1 + n, 1)).toISOString().slice(0, 10)
}

/** The calendar grid: whole weeks (Saturday first) covering the month, null for the days outside it. */
export function monthGrid(first: string): (string | null)[] {
  const [y, m] = ymd(first)
  const length = new Date(Date.UTC(y, m, 0)).getUTCDate()
  const lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 1) % 7 // JS Sunday=0 → Saturday-first index
  const cells: (string | null)[] = Array.from({ length: lead }, () => null)
  for (let d = 1; d <= length; d++) cells.push(addDays(first, d - 1))
  while (cells.length % 7) cells.push(null)
  return cells
}

/** "اتأجلت مرة" / "اتأجلت مرتين" / "اتأجلت 3 مرات" / "اتأجلت 11 مرة". */
export function postponedAr(n: number): string {
  if (n === 1) return 'اتأجلت مرة'
  if (n === 2) return 'اتأجلت مرتين'
  return n <= 10 ? `اتأجلت ${n} مرات` : `اتأجلت ${n} مرة`
}
