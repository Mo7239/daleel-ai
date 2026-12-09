// The lead score's numbers said plainly (batch L3): a probability as a percentage, a feature's value in words.
import type { ShapRow } from '@/lib/api'

/** 0.154 → "15%", 0.042 → "4.2%". */
export const pct = (p: number) => `${p >= 0.1 ? Math.round(p * 100) : Math.round(p * 1000) / 10}%`

const YES_NO = new Set(['budget_stated', 'asked_discount', 'waiting_request'])

/** A feature's value, said plainly. */
export function shownValue(f: ShapRow): string {
  if (f.value === null) return 'مش معروف'
  if (YES_NO.has(f.feature)) return f.value >= 0.5 ? 'أيوه' : 'لأ'
  if (f.feature === 'investor') return f.value >= 0.5 ? 'استثمار' : 'سكن'
  if (f.feature === 'cheapest_gap') return `${f.value > 0 ? '+' : ''}${Math.round(f.value * 100)}%`
  return Number.isInteger(f.value) ? String(f.value) : f.value.toFixed(1)
}
