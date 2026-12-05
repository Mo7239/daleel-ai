// The 3D tours (batch T1 API, T3 pages): a project's unit layouts ("نماذج") — a plan and a 360° per room, uploaded
// as one ZIP — and which layout a unit shows. Shapes mirror backend services/tours.py.
//
// The 360° convention (domain/tours.py): across the picture the view turns clockwise — u = 0 (and 1) looks east
// (the plan's +x), 0.25 south (+y, down on the plan), 0.5 west, 0.75 north; v = 0 is straight up, 0.5 the horizon.
// Every room's 360° shares it, so walking from room to room keeps the way you face.
import type { ApiClient } from './client'

/** A doorway in a room's 360°: walk through it to `to`. */
export type WalkTo = { to: string; label_ar: string; u: number; v: number }

export type TourRoom = {
  key: string
  name_ar: string
  kind: string
  area_m2: number
  outdoor: boolean
  windows: number
  pano_url: string | null // null: an outdoor space (no 360°), shown on the plan only
  camera: [number, number] // where the 360° was taken, metres on the plan
  walk_to: WalkTo[]
}

/** The plan, drawn by the API from the checked layout: placed in the page as is. A point in metres (x, y) is at
 *  ((x - origin[0]) * scale, (y - origin[1]) * scale) in the SVG's own units. */
export type TourPlan = { svg: string; origin: [number, number]; scale: number; width: number; height: number }

/** Output: GET /units/{code}/tour (anyone with the link) and a layout's preview on the team's side. */
export type Tour = {
  layout: string
  name_ar: string
  area_m2: number
  note_ar: string // "التصميم والفرش للتوضيح…"
  plan: TourPlan
  rooms: TourRoom[] // rooms with a 360° first, in the plan's order, then outdoors
  start: string // the room it opens in
}

export type TourMode = 'auto' | 'layout' | 'none'

/** One of a project's layouts, on the team's "النماذج" page. */
export type LayoutRow = {
  code: string
  name: string
  unit_type_code: string
  type_ar: string
  bathrooms: number
  finishing: string
  finishing_ar: string
  area_m2: number
  rooms: number // rooms with a 360°
  walk_points: number
  units: number // units showing it now (the ones it fits + the ones that chose it)
  version: number
  updated_at: string
}

/** Input of upload(): what the layout is called and which units it fits (type, bathrooms, finishing). */
export type LayoutMeta = { code: string; name?: string | null; unit_type_code: string; bathrooms: number; finishing: string }
export type LayoutEdit = { name: string; unit_type_code: string; bathrooms: number; finishing: string }

/** Output: a unit's tour on the team's side — what it shows now and what it could. */
export type UnitTour = {
  mode: TourMode
  layout: string | null // the layout it shows now (null: no tour)
  layout_name: string | null
  fits: string | null // the layout that fits it ("auto" picks it); null when none does
  options: { code: string; name: string; fits: boolean }[]
}
export type TourChoice = { mode: TourMode; layout?: string | null }

/** The layout that fits a unit: same type, bathrooms and finishing — the oldest of them (as the API picks). */
export function fittingLayout(rows: LayoutRow[], type: string, bathrooms: number | null | undefined, finishing: string): LayoutRow | null {
  return rows.find((r) => r.unit_type_code === type && r.bathrooms === bathrooms && r.finishing === finishing) ?? null
}

export function toursApi(api: ApiClient) {
  const project = (code: string) => `/staff/projects/${encodeURIComponent(code)}/layouts`
  const layout = (code: string, l: string) => `${project(code)}/${encodeURIComponent(l)}`
  const zip = (file: File, fields: Record<string, string> = {}) => {
    const form = new FormData()
    for (const [k, v] of Object.entries(fields)) form.append(k, v)
    form.append('file', file)
    return form
  }
  return {
    /** The site's "جوه الوحدة": anyone with the link. */
    tour: (unit: string, signal?: AbortSignal) => api.get<Tour>(`/units/${encodeURIComponent(unit)}/tour`, { signal }),
    layouts: (code: string, signal?: AbortSignal) => api.get<LayoutRow[]>(project(code), { auth: true, signal }),
    upload: (code: string, file: File, meta: LayoutMeta) =>
      api.post<LayoutRow>(
        project(code),
        zip(file, { layout: meta.code, unit_type_code: meta.unit_type_code, bathrooms: String(meta.bathrooms), finishing: meta.finishing, ...(meta.name ? { name: meta.name } : {}) }),
        { auth: true },
      ),
    replace: (code: string, l: string, file: File) => api.post<LayoutRow>(`${layout(code, l)}/file`, zip(file), { auth: true }),
    edit: (code: string, l: string, body: LayoutEdit) => api.request<LayoutRow>('PATCH', layout(code, l), { auth: true, body }),
    remove: (code: string, l: string) => api.post<void>(`${layout(code, l)}/delete`, undefined, { auth: true }),
    preview: (code: string, l: string, signal?: AbortSignal) => api.get<Tour>(`${layout(code, l)}/tour`, { auth: true, signal }),
    unitTour: (unit: string, signal?: AbortSignal) => api.get<UnitTour>(`/staff/units/${encodeURIComponent(unit)}/tour`, { auth: true, signal }),
    setUnitTour: (unit: string, choice: TourChoice) => api.request<UnitTour>('PUT', `/staff/units/${encodeURIComponent(unit)}/tour`, { auth: true, body: choice }),
  }
}

export type ToursApi = ReturnType<typeof toursApi>
