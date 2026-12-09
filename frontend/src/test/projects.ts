// A small project with a 3D model for the tests (batch M1): building A (phase 1) with an available, a sold and a
// reserved flat, and two townhouses (phase 3) — four frames, the shape GET /projects/{code} sends.
import type { ProjectCard, ProjectModel, ProjectPage, ProjectUnit } from '@/lib/api'

const unit = (code: string, over: Partial<ProjectUnit> = {}): ProjectUnit => ({
  code,
  building: 'A',
  floor: 0,
  unit_type: 'apartment_2br',
  type_ar: 'شقة غرفتين',
  bedrooms: 2,
  bathrooms: 2,
  area_m2: 118,
  garden_m2: 0,
  view_ar: 'حديقة',
  finishing_ar: 'تشطيب كامل',
  delivery: '2025-12-31',
  status: 'available',
  status_ar: 'متاحة',
  price_egp: 6535000,
  list_price_egp: null,
  has_tour: false,
  ...over,
})

export const UNITS: ProjectUnit[] = [
  unit('A-001', { has_tour: true, garden_m2: 45 }),
  unit('A-002', { status: 'sold', status_ar: 'اتباعت', price_egp: null }),
  unit('A-101', { floor: 1, status: 'reserved', status_ar: 'محجوزة', price_egp: null, unit_type: 'apartment_3br', type_ar: 'شقة 3 غرف' }),
  unit('T-001', { building: 'T', unit_type: 'townhouse', type_ar: 'تاون هاوس', price_egp: 10540000, delivery: '2029-06-30' }),
  unit('T-002', { building: 'T', unit_type: 'townhouse', type_ar: 'تاون هاوس', status: 'sold', status_ar: 'اتباعت', price_egp: null, delivery: '2029-06-30' }),
]

const square = (x: number, y: number, s: number): [number, number][] => [
  [x, y],
  [x + s, y],
  [x + s, y + s],
  [x, y + s],
]

export const MODEL: ProjectModel = {
  version: 1,
  aspect: 1.7778,
  frames: [1, 2, 3, 4].map((i) => ({ lg: `/media/masterplan/lg${i}.webp`, sm: `/media/masterplan/sm${i}.webp`, xl: `/media/masterplan/xl${i}.webp` })),
  shapes: Object.fromEntries(
    [1, 2, 3, 4].map((f) => [
      String(f),
      [
        { id: 'A', unit: null, polys: [square(0.2, 0.3, 0.2)], top: [0.3, 0.28] as [number, number] },
        { id: 'T', unit: 'T-001', polys: [square(0.6, 0.6, 0.05)], top: [0.62, 0.58] as [number, number] },
        { id: 'T', unit: 'T-002', polys: [square(0.7, 0.6, 0.05)], top: [0.72, 0.58] as [number, number] },
      ],
    ]),
  ),
  spots: {
    'A-001': { building: 'A', at: { '1': [0.25, 0.4], '2': [0.26, 0.4] }, best: 2 },
    'A-002': { building: 'A', at: { '1': [0.3, 0.4] }, best: 1 },
    'A-101': { building: 'A', at: { '3': [0.3, 0.35] }, best: 3 },
  },
}

const counts = (us: ProjectUnit[]) => ({
  available: us.filter((u) => u.status === 'available').length,
  reserved: us.filter((u) => u.status === 'reserved').length,
  sold: us.filter((u) => u.status === 'sold').length,
  total: us.length,
})

export const CARD: ProjectCard = {
  code: 'DALEEL',
  name_ar: 'دليل',
  developer_ar: 'زاوولف للتطوير العقاري',
  location_ar: 'التجمع الخامس، القاهرة الجديدة',
  governorate_ar: 'القاهرة',
  total_area_feddan: 42,
  counts: counts(UNITS),
  price_from: 6535000,
  phases: [
    { code: 'P1', name_ar: 'المرحلة الأولى', construction_ar: 'جاهزة للاستلام', construction_pct: 100, delivery: '2025-12-31', counts: counts(UNITS.slice(0, 3)) },
    { code: 'P3', name_ar: 'المرحلة الثالثة', construction_ar: 'على الخريطة', construction_pct: 10, delivery: '2029-06-30', counts: counts(UNITS.slice(3)) },
  ],
  cover_url: '/media/masterplan/lg1.webp',
  has_model: true,
  has_live: false,
  turn: MODEL.frames,
}

export const PAGE: ProjectPage = {
  project: CARD,
  buildings: [
    { code: 'A', label_ar: 'عمارة A', phase: 'P1', floors: 2, counts: counts(UNITS.slice(0, 3)), price_from: 6535000 },
    { code: 'T', label_ar: 'التاون هاوس', phase: 'P3', floors: 1, counts: counts(UNITS.slice(3)), price_from: 10540000 },
  ],
  units: UNITS,
  model: MODEL,
  live: null,
}
