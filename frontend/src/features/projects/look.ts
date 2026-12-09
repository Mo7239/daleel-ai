// How a unit's status and a project's numbers look on the projects pages: one place, so the model, the floors grid,
// the cards and the legend always agree.
import type { StatusCounts, UnitStatus } from '@/lib/api'

export const STATUS: Record<UnitStatus, { label: string; plural: string; color: string; dot: string; cell: string }> = {
  available: { label: 'متاحة', plural: 'متاح', color: '#9dbf8e', dot: 'bg-ok', cell: 'border-ok/60 bg-ok/22 text-ok-text hover:bg-ok/35' },
  reserved: { label: 'محجوزة', plural: 'محجوز', color: '#e3b05a', dot: 'bg-warn', cell: 'border-warn/55 bg-warn/18 text-warn-text hover:bg-warn/30' },
  sold: { label: 'اتباعت', plural: 'مباع', color: '#7a7771', dot: 'bg-graphite', cell: 'border-line-strong bg-cream/5 text-faint hover:bg-cream/10' },
}

export const STATUSES: UnitStatus[] = ['available', 'reserved', 'sold']

/** On the live 3D model (and its legend): stronger colours that still read as a wash over a beige facade in sunlight;
 * sold is a cool slate, apart from the warm walls. */
export const MODEL_COLOR: Record<UnitStatus, string> = { available: '#46d17f', reserved: '#f3ab35', sold: '#4d5670' }

/** 4180000 → "4.18 مليون". */
export function millions(egp: number): string {
  return `${(egp / 1_000_000).toFixed(2).replace(/\.?0+$/, '')} مليون`
}

/** The share of a project already sold or reserved, 0–100 (what a buyer reads as "الطلب عليه"). */
export function taken(c: StatusCounts): number {
  return c.total ? Math.round(((c.sold + c.reserved) / c.total) * 100) : 0
}

/** 0 → "أرضي", 1 → "الدور 1". */
export const floorName = (f: number) => (f === 0 ? 'أرضي' : `الدور ${f}`)
