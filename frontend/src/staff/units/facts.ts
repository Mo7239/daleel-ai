// Shared by the units pages: the empty form, what is missing, the API's decimal format, the status colours, and how
// a price reads in its market (a flat for rent's is monthly; a plot's form takes a price per m²).
import type { DeskUnitFacts, Market } from '@/lib/api'

export const MIN_PHOTOS = 3
export const STATUS_TONE: Record<string, string> = { available: 'bg-ok/15 text-ok', reserved: 'bg-warn/15 text-warn', sold: 'bg-cream/8 text-muted' }

export const EMPTY_FACTS: DeskUnitFacts = { unit_type_code: '', floor: 0, area_m2: '', garden_m2: '0', view: '', finishing: '', delivery_date: '', rent: null }

/** A plot's flat-only facts: fixed values the API keeps and nobody is shown (its type is "قطعة أرض"). */
const LAND_FIXED = { unit_type_code: 'land_plot', floor: 0, garden_m2: '0', view: 'street', finishing: 'semi_finished', bathrooms: null } as const

export const EMPTY_LAND = { land_use: '', build_ratio_pct: null, floors_above_ground: null, frontage_m: '', street_width_m: '', facades: 1, utilities: '', papers: '' }

/** The empty form for a project's market: a flat for rent starts with a 12-month contract; a plot with one facade. */
export function emptyFacts(market: Market): DeskUnitFacts {
  if (market === 'rent') return { ...EMPTY_FACTS, rent: { deposit_egp: null, min_months: 12, furnishing: '' } }
  if (market === 'land') return { ...EMPTY_FACTS, ...LAND_FIXED, land: EMPTY_LAND }
  return EMPTY_FACTS
}

/** The form's facts for a market (a project picked after typing): each market's own part, the others' dropped. */
export function forMarket(f: DeskUnitFacts, market: Market): DeskUnitFacts {
  const base = { ...f, rent: null, land: null }
  if (market === 'rent') return { ...base, rent: f.rent ?? emptyFacts('rent').rent }
  if (market === 'land') return { ...base, ...LAND_FIXED, land: f.land ?? EMPTY_LAND }
  return f.unit_type_code === 'land_plot' ? { ...base, unit_type_code: '', view: '', finishing: '' } : base
}

/** "التسليم" for sale, "متاحة من" for a flat for rent or a plot (the same date underneath). */
export const dateLabel = (market: Market) => (market === 'sale' ? 'التسليم' : 'متاحة من')

/** The price's name in the form: "السعر", "الإيجار الشهري", or a plot's "سعر المتر". */
export const priceLabel = (market: Market) => (market === 'rent' ? 'الإيجار الشهري' : market === 'land' ? 'سعر المتر' : 'السعر')

/** The building's name in the forms and lists: a land project's are blocks. */
export const blockWord = (market: Market) => (market === 'land' ? 'البلوك' : 'العمارة')

/** A price as the lists show it: "4,250,000" or "8,500 / شهر" (words like "بيتحدّث" stay as they are). */
export const withMonth = (priceAr: string, market: Market) => (market === 'rent' && /\d/.test(priceAr) ? `${priceAr} / شهر` : priceAr)

/** The lowest price the form accepts: a total, a monthly rent, or a plot's price per m² (its total is checked too). */
export const minPrice = (market: Market) => (market === 'rent' ? 500 : market === 'land' ? 100 : 100_000)

/** What is still missing, in the words the form shows ("المساحة"). */
export function missingFacts(f: DeskUnitFacts, market: Market = 'sale'): string[] {
  const out: string[] = []
  if (market === 'land') {
    if (!(Number(f.area_m2) > 0)) out.push('المساحة')
    if (!f.land?.land_use) out.push('الاستخدام')
    if (!f.land?.build_ratio_pct || f.land.build_ratio_pct > 100) out.push('نسبة البناء')
    if (f.land?.floors_above_ground == null) out.push('الارتفاع')
    if (!(Number(f.land?.frontage_m) > 0)) out.push('الواجهة')
    if (!(Number(f.land?.street_width_m) > 0)) out.push('عرض الشارع')
    if (!f.land?.utilities) out.push('المرافق')
    if (!f.land?.papers) out.push('الورق')
    if (!f.delivery_date) out.push(dateLabel(market))
    return out
  }
  if (!f.unit_type_code) out.push('النوع')
  if (!f.bathrooms || f.bathrooms < 1 || f.bathrooms > 10) out.push('الحمامات')
  if (!(Number(f.area_m2) > 0)) out.push('المساحة')
  if (f.garden_m2 === '' || Number(f.garden_m2) < 0) out.push('الجاردن')
  if (!f.view) out.push('الفيو')
  if (!f.finishing) out.push('التشطيب')
  if (!f.delivery_date) out.push(dateLabel(market))
  if (market === 'rent') {
    if (f.rent?.deposit_egp == null || f.rent.deposit_egp < 0) out.push('التأمين')
    if (!f.rent?.min_months || f.rent.min_months < 1 || f.rent.min_months > 60) out.push('أقل مدة')
    if (!f.rent?.furnishing) out.push('الفرش')
  }
  return out
}

/** Decimals as the API wants them ("125.5" → "125.50"); each market sends only its own part. */
export function cleanFacts(f: DeskUnitFacts): DeskUnitFacts {
  const land = f.land ? { ...f.land, frontage_m: Number(f.land.frontage_m).toFixed(2), street_width_m: Number(f.land.street_width_m).toFixed(2) } : null
  return { ...f, area_m2: Number(f.area_m2).toFixed(2), garden_m2: Number(f.garden_m2 || 0).toFixed(2), rent: f.rent ?? null, land, bathrooms: land ? null : (f.bathrooms ?? null) }
}
