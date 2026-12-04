// Times in a support chat, in Cairo whatever the computer's own time zone: "10:06 الصبح" under a message, and the
// day between messages ("النهارده", "امبارح", "الخميس 3 ديسمبر").
const PARTS = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Africa/Cairo',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})
const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']
const WEEKDAYS = ['الأحد', 'الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت']

function parts(iso: string | Date) {
  const p = Object.fromEntries(PARTS.formatToParts(new Date(iso)).map((x) => [x.type, x.value]))
  return { y: Number(p.year), m: Number(p.month), d: Number(p.day), h: Number(p.hour), min: p.minute ?? '00' }
}

/** Cairo's calendar day of a moment ("2026-12-01"). */
export function cairoDay(iso: string | Date): string {
  const { y, m, d } = parts(iso)
  return `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
}

/** "10:06 الصبح" · "1:30 الضهر" · "4:15 العصر" · "8:40 بالليل" · "1:15 بالليل" (after midnight). */
export function clockAr(iso: string): string {
  const { h, min } = parts(iso)
  const part = h < 5 ? 'بالليل' : h < 12 ? 'الصبح' : h < 15 ? 'الضهر' : h < 17 ? 'العصر' : h < 19 ? 'المسا' : 'بالليل'
  return `${h % 12 || 12}:${min} ${part}`
}

/** The day line between messages: "النهارده" · "امبارح" · "الخميس 3 ديسمبر". */
export function dayAr(iso: string, now: Date = new Date()): string {
  const day = cairoDay(iso)
  if (day === cairoDay(now)) return 'النهارده'
  if (day === cairoDay(new Date(now.getTime() - 86_400_000))) return 'امبارح'
  const { y, m, d } = parts(iso)
  const weekday = new Date(Date.UTC(y, m - 1, d)).getUTCDay()
  return `${WEEKDAYS[weekday] ?? ''} ${d} ${MONTHS[m - 1] ?? ''}`
}

/** A short time for a list row: the clock today, else the day ("امبارح", "الخميس 3 ديسمبر"). */
export function rowTime(iso: string | null, now: Date = new Date()): string {
  if (!iso) return ''
  return cairoDay(iso) === cairoDay(now) ? clockAr(iso) : dayAr(iso, now)
}
