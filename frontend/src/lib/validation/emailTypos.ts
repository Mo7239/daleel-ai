// "قصدك gmail.com؟" — a hint under the email box when the domain is one letter away from a common one.
// Only a suggestion: "gmial.com" COULD be a real domain, so nothing is ever blocked or changed by itself.

const COMMON_DOMAINS = [
  'gmail.com',
  'yahoo.com',
  'hotmail.com',
  'outlook.com',
  'icloud.com',
  'live.com',
  'msn.com',
  'yahoo.co.uk',
  'outlook.sa',
] as const

/** Output: the corrected full address, or null when nothing looks off. */
export function suggestEmail(email: string): string | null {
  const at = email.lastIndexOf('@')
  if (at < 1) return null
  const local = email.slice(0, at)
  const domain = email.slice(at + 1).trim().toLowerCase()
  if (domain.length < 4 || (COMMON_DOMAINS as readonly string[]).includes(domain)) return null

  let best: string | null = null
  let bestDistance = 3 // suggest only for 1–2 typos
  for (const known of COMMON_DOMAINS) {
    const d = distance(domain, known)
    if (d < bestDistance) {
      best = known
      bestDistance = d
    }
  }
  return best ? `${local}@${best}` : null
}

/** Damerau–Levenshtein (optimal string alignment): typos, missing/extra letters, and swapped neighbours ("gmial"). */
function distance(a: string, b: string): number {
  const rows = a.length + 1
  const cols = b.length + 1
  const d: number[][] = Array.from({ length: rows }, (_, i) => Array.from({ length: cols }, (_, j) => (i === 0 ? j : j === 0 ? i : 0)))
  const at = (i: number, j: number) => d[i]?.[j] ?? Number.POSITIVE_INFINITY
  for (let i = 1; i < rows; i++) {
    for (let j = 1; j < cols; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1
      let best = Math.min(at(i - 1, j) + 1, at(i, j - 1) + 1, at(i - 1, j - 1) + cost)
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) best = Math.min(best, at(i - 2, j - 2) + 1)
      const row = d[i]
      if (row) row[j] = best
    }
  }
  return at(a.length, b.length)
}