// How a signed-in device is named on بياناتي (from the browser's user agent) and when it was last used.

/** "Mozilla/5.0 (Windows NT 10.0…) Chrome/131…" → "Chrome على Windows". Good enough to recognise your own device. */
export function deviceName(userAgent: string | null): string {
  if (!userAgent) return 'جهاز مش معروف'
  const ua = userAgent
  const browser = /Edg\//.test(ua) ? 'Edge' : /OPR\//.test(ua) ? 'Opera' : /Firefox\//.test(ua) ? 'Firefox' : /Chrome\//.test(ua) ? 'Chrome' : /Safari\//.test(ua) ? 'Safari' : null
  const system = /Android/.test(ua) ? 'Android' : /iPhone|iPad/.test(ua) ? 'iPhone' : /Windows/.test(ua) ? 'Windows' : /Mac OS X/.test(ua) ? 'Mac' : /Linux/.test(ua) ? 'Linux' : null
  if (browser && system) return `${browser} على ${system}`
  return browser ?? system ?? 'جهاز مش معروف'
}

const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']

/** "2026-11-24T20:15:00Z" → "24 نوفمبر، 10:15" (the browser's own time zone). */
export function shortDate(iso: string): string {
  const d = new Date(iso)
  return `${d.getDate()} ${MONTHS[d.getMonth()] ?? ''}، ${d.getHours()}:${String(d.getMinutes()).padStart(2, '0')}`
}
