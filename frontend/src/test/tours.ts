// A small layout's tour for the tests (batch T3): a reception, a kitchen and a corridor with their 360°, and a
// balcony on the plan only — the shape GET /units/{code}/tour sends.
import type { LayoutRow, Tour } from '@/lib/api'

const room = (key: string, name_ar: string, over: Partial<Tour['rooms'][number]> = {}): Tour['rooms'][number] => ({
  key,
  name_ar,
  kind: key,
  area_m2: 20,
  outdoor: false,
  windows: 1,
  pano_url: `/media/tours/${key}.jpg`,
  camera: [3, 3],
  walk_to: [],
  ...over,
})

export const TOUR: Tour = {
  layout: 'A3',
  name_ar: 'شقة تجربة',
  area_m2: 72,
  note_ar: 'التصميم والفرش للتوضيح · المساحات تقريبية',
  plan: {
    svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 448"><g class="room" data-room="reception"><polygon class="bg" points="0,0 1,1"/></g><g class="room" data-room="kitchen"><polygon class="bg" points="0,0 1,1"/></g><g class="room" data-room="balcony"><polygon class="bg" points="0,0 1,1"/></g></svg>',
    origin: [-0.9, -0.9],
    scale: 64,
    width: 640,
    height: 448,
  },
  rooms: [
    room('reception', 'الريسبشن', { area_m2: 30, walk_to: [{ to: 'kitchen', label_ar: 'المطبخ', u: 0.1, v: 0.55 }, { to: 'corridor', label_ar: 'الطرقة', u: 0.6, v: 0.55 }] }),
    room('kitchen', 'المطبخ', { area_m2: 24.5, walk_to: [{ to: 'reception', label_ar: 'الريسبشن', u: 0.4, v: 0.55 }] }),
    room('corridor', 'الطرقة', { area_m2: 18 }),
    room('balcony', 'البلكونة', { outdoor: true, pano_url: null, area_m2: 6 }),
  ],
  start: 'reception',
}

export const A3_ROW: LayoutRow = {
  code: 'A3',
  name: 'شقة تجربة',
  unit_type_code: 'apartment_3br',
  type_ar: 'شقة 3 غرف',
  bathrooms: 2,
  finishing: 'fully_finished',
  finishing_ar: 'تشطيب كامل',
  area_m2: 72,
  rooms: 3,
  walk_points: 4,
  units: 12,
  version: 1,
  updated_at: '2026-12-05T10:00:00Z',
}
