// "ضيفه للتقويم": a standard calendar file (.ics) that Google Calendar, Outlook and phone calendars all open.
import type { MyViewing } from '@/lib/api'

/** "2026-12-05T13:00:00+02:00" → "20261205T110000Z" (calendar files want UTC). */
export function icsTime(iso: string): string {
  return new Date(iso).toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
}

/** Commas, semicolons and backslashes are special in .ics text: escape them. */
const text = (value: string) => value.replace(/\\/g, '\\\\').replace(/([,;])/g, '\\$1').replace(/\n/g, '\\n')

/** Input: the viewing, the unit's title and where it happens. Output: the file's text (CRLF lines, as the standard asks). */
export function viewingIcs(viewing: MyViewing, unitTitle: string, place: string, now = new Date()): string {
  const end = new Date(new Date(viewing.starts_at).getTime() + viewing.minutes * 60_000).toISOString()
  return [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//Daleel//Viewings//AR',
    'CALSCALE:GREGORIAN',
    'BEGIN:VEVENT',
    `UID:${viewing.code}@daleel`,
    `DTSTAMP:${icsTime(now.toISOString())}`,
    `DTSTART:${icsTime(viewing.starts_at)}`,
    `DTEND:${icsTime(end)}`,
    `SUMMARY:${text(`معاينة ${unitTitle} (${viewing.unit_code})`)}`,
    `LOCATION:${text(place)}`,
    `DESCRIPTION:${text(`كود الحجز: ${viewing.code}`)}`,
    'BEGIN:VALARM',
    'TRIGGER:-PT2H',
    'ACTION:DISPLAY',
    `DESCRIPTION:${text('معاد المعاينة بعد ساعتين')}`,
    'END:VALARM',
    'END:VEVENT',
    'END:VCALENDAR',
    '',
  ].join('\r\n')
}

/** Starts the download of the viewing's .ics file. */
export function downloadIcs(viewing: MyViewing, unitTitle: string, place: string) {
  const url = URL.createObjectURL(new Blob([viewingIcs(viewing, unitTitle, place)], { type: 'text/calendar;charset=utf-8' }))
  const link = Object.assign(document.createElement('a'), { href: url, download: `daleel-${viewing.code}.ics` })
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
