// How a unit's facts are written on the site (cards, unit page, chat): one place, so every screen says it the same way.
import type { UnitCard, UnitStatus } from '@/lib/api'

const MONTHS = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر']

/** 9125000 → "9,125,000" (Latin digits with commas: what Egyptian property sites use for prices). */
export function money(egp: number): string {
  return egp.toLocaleString('en-US')
}

/** "2027-06-30" → "يونيو 2027". Read from the text itself: no time zone can move it to another month. */
export function monthYear(isoDate: string): string {
  const [year, month] = isoDate.split('-')
  return `${MONTHS[Number(month) - 1] ?? ''} ${year ?? ''}`.trim()
}

/** "2026-12-31" → "31 ديسمبر". */
export function dayMonth(isoDate: string): string {
  const [, month, day] = isoDate.split('-')
  return `${Number(day)} ${MONTHS[Number(month) - 1] ?? ''}`.trim()
}

/** A live offer on the card: "خصم 5% لحد 31 ديسمبر" (null when there is none). */
export function offerText(card: Pick<UnitCard, 'was_price_egp' | 'offer_pct' | 'offer_ends'>): string | null {
  if (!card.was_price_egp || !card.offer_pct) return null
  const pct = Number.isInteger(card.offer_pct) ? card.offer_pct : card.offer_pct.toFixed(1)
  return `خصم ${pct}%${card.offer_ends ? ` لحد ${dayMonth(card.offer_ends)}` : ''}`
}

/** A flat for rent (batch R1): its price is monthly, its date is "متاحة من", and "sold" reads "اتأجرت". */
export const isRent = (card: Pick<UnitCard, 'market'>) => card.market === 'rent'

/** A plot of land (batch L1): its price is the total, its date "متاحة من", and what matters is the price per m². */
export const isLand = (card: Pick<UnitCard, 'market'>) => card.market === 'land'

/** 5,400,000 for 600 m² → 9,000 (rounded). */
export const perM2 = (card: Pick<UnitCard, 'price_egp' | 'area_m2'>) => (card.price_egp && card.area_m2 ? Math.round(card.price_egp / card.area_m2) : null)

/** 1 → "واجهة واحدة", 2 → "ناصية", 3 → "3 واجهات". */
export const facadesText = (n: number) => (n === 1 ? 'واجهة واحدة' : n === 2 ? 'ناصية' : `${n} واجهات`)

/** A plot's title: "قطعة أرض 600 م²". */
export const plotTitle = (card: Pick<UnitCard, 'area_m2'>) => `قطعة أرض ${area(card.area_m2)} م²`

/** Today as "2026-12-04" (local), to compare with a rent flat's "متاحة من". */
const today = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** For rent: is it free to move into today? For sale: is it ready to be handed over? */
export const readyNow = (card: Pick<UnitCard, 'ready_now' | 'delivery' | 'market'>) => (isRent(card) || isLand(card) ? card.delivery <= today() : card.ready_now)

/** "جاهزة للاستلام" or "تسليم يونيو 2027"; a flat for rent: "متاحة دلوقتي" or "متاحة من 15 ديسمبر". */
export function deliveryText(card: Pick<UnitCard, 'ready_now' | 'delivery' | 'market'>): string {
  if (isRent(card) || isLand(card)) return readyNow(card) ? 'متاحة دلوقتي' : `متاحة من ${dayMonth(card.delivery)}`
  return card.ready_now ? 'جاهزة للاستلام' : `تسليم ${monthYear(card.delivery)}`
}

/** What follows the number: "ج.م", or "ج.م / شهر" for a monthly rent. */
export const priceUnit = (card: Pick<UnitCard, 'market'>) => (isRent(card) ? 'ج.م / شهر' : 'ج.م')

/** A unit's status in words: a flat for rent that is taken "اتأجرت", a flat for sale "اتباعت". */
export function statusText(card: Pick<UnitCard, 'status' | 'market'>): string {
  return card.status === 'sold' && isRent(card) ? 'اتأجرت' : STATUS_AR[card.status]
}

/** 0 → "أرضي", 4 → "دور 4" (short: it sits in the card's spec row). */
export function floorText(floor: number): string {
  return floor === 0 ? 'أرضي' : `دور ${floor}`
}

/** "شقة 3 غرف" + "بجنينة" when it has one; a plot: "قطعة أرض 600 م²". */
export function unitTitle(card: Pick<UnitCard, 'type_ar' | 'garden_m2'> & Partial<Pick<UnitCard, 'market' | 'area_m2'>>): string {
  if (card.market === 'land' && card.area_m2) return plotTitle({ area_m2: card.area_m2 })
  return card.garden_m2 > 0 ? `${card.type_ar} بجنينة` : card.type_ar
}

/** 173 → "173", 165.5 → "165.5" (no ".0"). */
export function area(m2: number): string {
  return Number.isInteger(m2) ? String(m2) : m2.toFixed(1)
}

/** "محجوزة لعميل": someone paid the deposit (not a viewing — viewings never change a unit's status). */
export const STATUS_AR: Record<UnitStatus, string> = { available: 'متاحة', reserved: 'محجوزة لعميل', sold: 'اتباعت' }

/** An available unit whose price may not be said right now (two sources disagree / no approved list today). */
export const PRICE_UPDATING = 'السعر بيتحدّث حاليًا'

/** 0 → "الأرضي", 4 → "الرابع" … for the unit page's sentences ("الدور الأرضي"). Above 10: "الدور 12". */
export function floorLong(floor: number): string {
  const ORDINALS = ['الأرضي', 'الأول', 'التاني', 'التالت', 'الرابع', 'الخامس', 'السادس', 'السابع', 'التامن', 'التاسع', 'العاشر']
  return floor < ORDINALS.length ? `الدور ${ORDINALS[floor] ?? ''}` : `الدور ${floor}`
}
