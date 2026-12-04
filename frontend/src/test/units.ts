// Realistic units for the tests (the real master data's values: A-019 is a ground-floor 3-bedroom in phase 1).
import type { UnitCard, UnitFilters, UnitPage, UnitProfile } from '@/lib/api'

export function card(over: Partial<UnitCard> = {}): UnitCard {
  return {
    code: 'A-019',
    type_ar: 'شقة 3 غرف',
    phase_ar: 'المرحلة الأولى',
    price_egp: 9_125_000,
    area_m2: 173,
    garden_m2: 61,
    bedrooms: 3,
    bathrooms: 2,
    floor: 0,
    view_ar: 'داخلي',
    finishing_ar: 'تشطيب كامل',
    delivery: '2025-12-31',
    status: 'available',
    cover_url: '/media/photos/0123456789abcdef/card.webp',
    url: '/units/A-019',
    ready_now: true,
    photo_count: 6,
    ...over,
  }
}

export const B104 = card({
  code: 'B-104', phase_ar: 'المرحلة الثانية', price_egp: 7_640_000, area_m2: 165, garden_m2: 0, floor: 1,
  finishing_ar: 'نصف تشطيب', delivery: '2027-06-30', url: '/units/B-104', ready_now: false, cover_url: null, photo_count: 0,
})

export function page(items: UnitCard[], over: Partial<UnitPage> = {}): UnitPage {
  return { items, total: items.length, page: 1, pages: items.length ? 1 : 0, page_size: 12, ...over }
}

export const FILTERS: UnitFilters = {
  total: 100,
  unit_types: [
    { value: 'apartment_2br', label: 'شقة غرفتين', count: 37 },
    { value: 'apartment_3br', label: 'شقة 3 غرف', count: 48 },
    { value: 'duplex', label: 'دوبلكس', count: 3 },
    { value: 'townhouse', label: 'تاون هاوس', count: 12 },
  ],
  phases: [
    { value: 'P1', label: 'المرحلة الأولى', count: 18 },
    { value: 'P2', label: 'المرحلة الثانية', count: 40 },
    { value: 'P3', label: 'المرحلة الثالثة', count: 42 },
  ],
  finishings: [
    { value: 'fully_finished', label: 'تشطيب كامل', count: 18 },
    { value: 'semi_finished', label: 'نصف تشطيب', count: 82 },
  ],
  views: [
    { value: 'garden', label: 'حديقة', count: 37 },
    { value: 'pool', label: 'حمام سباحة', count: 14 },
    { value: 'internal', label: 'داخلي', count: 39 },
    { value: 'street', label: 'شارع رئيسي', count: 10 },
  ],
  price: { min: 4_180_000, max: 12_795_000 },
  area: { min: 110, max: 287 },
  floors: { min: 0, max: 9 },
}

/** A unit's page as GET /units/{code} sends it (A-019's real phase-1 plans: cash -5%, 30% down over 3 years). */
export function profile(over: Partial<UnitProfile> = {}): UnitProfile {
  return {
    card: card(),
    price_note_ar: null,
    building: 'A',
    phase_code: 'P1',
    construction_ar: 'جاهزة للاستلام',
    construction_pct: 100,
    project_ar: 'دليل',
    location_ar: 'التجمع الخامس، القاهرة الجديدة',
    photos: ['a', 'b', 'c', 'd', 'e', 'f'].map((k) => ({
      card: `/media/photos/${k.repeat(16)}/card.webp`,
      large: `/media/photos/${k.repeat(16)}/large.webp`,
    })),
    video_url: '/media/videos/0123456789abcdef.mp4',
    plans: [
      { code: 'PP-CASH', name_ar: 'دفع كاش', discount_pct: 5, net_price_egp: 8_668_750, down_payment_pct: 100, down_payment_egp: 8_668_750, years: 0, installments_count: 0, installment_egp: 0, frequency_ar: '' },
      { code: 'PP-R3', name_ar: 'استلام فوري على 3 سنوات', discount_pct: 0, net_price_egp: 9_125_000, down_payment_pct: 30, down_payment_egp: 2_737_500, years: 3, installments_count: 12, installment_egp: 532_292, frequency_ar: 'كل 3 شهور' },
    ],
    similar_url: '/units?type=apartment_3br&phase=P1',
    my_viewing: null,
    ...over,
  }
}
