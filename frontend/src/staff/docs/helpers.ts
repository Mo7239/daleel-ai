// Plain helpers of "المستندات" (no components here, so fast refresh keeps working on the pages).

/** While a version is being prepared, the board and the document's page ask again this often. */
export const POLL_MS = 2500

export const TONE = {
  ok: 'bg-ok/15 text-ok',
  warn: 'bg-warn/15 text-warn',
  bad: 'bg-late/15 text-late-text',
  dim: 'bg-cream/8 text-muted',
} as const

/** "1.2" → "1.3"; anything else → "" (the admin types it). No live version → "1.0". */
export function nextLabel(live: string | undefined): string {
  if (!live) return '1.0'
  const m = /^(\d+)\.(\d+)$/.exec(live)
  return m ? `${m[1]}.${Number(m[2]) + 1}` : ''
}

/** 1 → "صفحة واحدة", 2 → "صفحتين", 3-10 → "3 صفحات", more → "12 صفحة". */
export function pagesAr(n: number): string {
  if (n === 1) return 'صفحة واحدة'
  if (n === 2) return 'صفحتين'
  return n <= 10 ? `${n} صفحات` : `${n} صفحة`
}

/** Opens a PDF blob in a new tab (the file needs the sign-in, so it is fetched first). */
export function openBlob(blob: Blob) {
  const url = URL.createObjectURL(blob)
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
