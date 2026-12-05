// "نماذج الوحدات" (batch T3): a project's layouts — upload a ZIP with the units it fits, the API's reason when it
// refuses one, replace a ZIP, delete one — and a unit's tour on its page and on the new-unit form.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { DeskUnit, LayoutRow, UnitChoices, UnitTour } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'
import { A3_ROW } from '@/test/tours'

const SALES = { ...NOUR, must_change_password: false }
const CHOICES: UnitChoices = {
  project: 'DALEEL',
  project_ar: 'دليل',
  market: 'sale',
  furnishings: [],
  land_uses: [],
  utilities: [],
  papers: [],
  prefix: null,
  next_code: null,
  buildings: [{ id: 'b1', code: 'A', phase_ar: 'المرحلة الأولى', next_code: 'A-201' }],
  types: [
    { value: 'apartment_3br', label: 'شقة 3 أوض', bathrooms: 2 },
    { value: 'land_plot', label: 'قطعة أرض' },
  ],
  views: [{ value: 'pool', label: 'حمام سباحة' }],
  finishings: [{ value: 'fully_finished', label: 'تشطيب كامل' }],
  max_photos: 6,
  max_image_mb: 15,
  max_video_mb: 300,
  max_tour_mb: 150,
}
const B2: LayoutRow = { ...A3_ROW, code: 'B2', name: 'شقة 3 أوض بحمام', bathrooms: 1, units: 0 }
const zip = () => new File(['PK'], 'a3.zip', { type: 'application/zip' })

describe('نماذج الوحدات', () => {
  it('uploads a layout with the units it fits, shows the API reason when it refuses one, and deletes one', async () => {
    let rows: LayoutRow[] = [B2]
    const sent: Record<string, string>[] = []
    const { user } = renderStaff('/projects/DALEEL/layouts', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json(CHOICES)),
        http.get(`${API}/staff/projects/DALEEL/layouts`, () => HttpResponse.json(rows)),
        http.post(`${API}/staff/projects/DALEEL/layouts`, async ({ request }) => {
          const form = await request.formData()
          sent.push(Object.fromEntries([...form.entries()].map(([k, v]) => [k, typeof v === 'string' ? v : v.name])))
          if (sent.length === 1) return HttpResponse.json({ error: { code: 'validation_failed', message_ar: 'ناقص صورة 360 لـ: المطبخ.' } }, { status: 422 })
          rows = [A3_ROW, B2]
          return HttpResponse.json(A3_ROW, { status: 201 })
        }),
        http.post(`${API}/staff/projects/DALEEL/layouts/B2/delete`, () => {
          rows = [A3_ROW]
          return new HttpResponse(null, { status: 204 })
        }),
      ],
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'نماذج الوحدات · دليل' })).toBeInTheDocument()
    expect(screen.getByText('مفيش وحدات بتعرضه دلوقتي', { exact: false })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'ارفع نموذج (ZIP)' }))
    const dialog = screen.getByRole('dialog', { name: 'نموذج جديد' })
    const go = within(dialog).getByRole('button', { name: 'ارفع النموذج' })
    expect(go).toBeDisabled()
    expect(within(dialog).getByLabelText('النوع')).not.toHaveTextContent('قطعة أرض') // lands have no layouts
    await user.upload(within(dialog).getByLabelText('ملف النموذج (ZIP)'), zip())
    expect(dialog).toHaveTextContent('a3.zip')
    await user.type(within(dialog).getByLabelText('كود النموذج'), 'a3')
    await user.selectOptions(within(dialog).getByLabelText('النوع'), 'apartment_3br')
    await user.type(within(dialog).getByLabelText('عدد الحمامات'), '2')
    await user.selectOptions(within(dialog).getByLabelText('التشطيب'), 'fully_finished')
    await user.click(go)
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('ناقص صورة 360 لـ: المطبخ.')
    await user.click(go)
    expect(await screen.findByRole('status')).toHaveTextContent('اترفع A3: 3 أوض 360. بيظهر دلوقتي في 12 وحدات.')
    expect(sent[1]).toEqual({ layout: 'A3', unit_type_code: 'apartment_3br', bathrooms: '2', finishing: 'fully_finished', file: expect.any(String) }) // the ZIP as a file part

    await user.click(await screen.findByRole('button', { name: 'امسح B2' }))
    await user.click(screen.getByRole('button', { name: 'امسح النموذج' }))
    expect(await screen.findByRole('status')).toHaveTextContent('اتمسح النموذج B2.')
    expect(screen.queryByRole('button', { name: 'امسح B2' })).not.toBeInTheDocument()
  })
})

const TOUR: UnitTour = { mode: 'auto', layout: 'A3', layout_name: 'شقة تجربة', fits: 'A3', options: [{ code: 'A3', name: 'شقة تجربة', fits: true }, { code: 'B2', name: 'شقة 3 أوض بحمام', fits: false }] }
const UNIT: DeskUnit = {
  code: 'A-019',
  project: 'DALEEL',
  project_ar: 'دليل',
  market: 'sale',
  building_id: 'b1',
  building: 'A',
  phase_ar: 'المرحلة الأولى',
  status: 'available',
  status_ar: 'متاحة',
  facts: { unit_type_code: 'apartment_3br', floor: 4, area_m2: '165.00', garden_m2: '0.00', view: 'pool', finishing: 'fully_finished', delivery_date: '2027-06-30', bathrooms: 2 },
  type_ar: 'شقة 3 أوض',
  photos: [],
  video: null,
  favorites: 0,
  viewings: [],
  price_ar: '4,250,000',
  listed: true,
  price_request: null,
  prices: [],
  history: [],
  tour: TOUR,
}

describe("a unit's tour", () => {
  it('shows the layout that fits; another one or none is saved on its own button', async () => {
    const put: unknown[] = []
    const { user } = renderStaff('/units/A-019', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json(CHOICES)),
        http.get(`${API}/staff/units/A-019`, () => HttpResponse.json(UNIT)),
        http.put(`${API}/staff/units/A-019/tour`, async ({ request }) => {
          const body = (await request.json()) as { mode: string; layout?: string }
          put.push(body)
          return HttpResponse.json(body.mode === 'none' ? { ...TOUR, mode: 'none', layout: null, layout_name: null } : { ...TOUR, mode: 'layout', layout: 'B2', layout_name: 'شقة 3 أوض بحمام' })
        }),
      ],
    })
    const section = await screen.findByRole('region', { name: 'الجولة 3D' })
    expect(section).toHaveTextContent('الحالي: النموذج A3 (شقة تجربة)')
    expect(within(section).getByRole('radio', { name: /النموذج المطابق: A3/ })).toBeChecked()
    expect(within(section).queryByRole('button', { name: 'احفظ الجولة' })).not.toBeInTheDocument()
    expect(within(section).getByRole('link', { name: 'نماذج دليل' })).toHaveAttribute('href', '/projects/DALEEL/layouts')

    await user.click(within(section).getByRole('radio', { name: /نموذج تاني/ }))
    expect(within(section).getByRole('combobox', { name: 'النموذج' })).toHaveValue('B2')
    await user.click(within(section).getByRole('button', { name: 'احفظ الجولة' }))
    expect(await screen.findByRole('status')).toHaveTextContent('الوحدة بتعرض النموذج B2 دلوقتي.')

    await user.click(within(section).getByRole('radio', { name: /من غير جولة/ }))
    await user.click(within(section).getByRole('button', { name: 'احفظ الجولة' }))
    expect(await screen.findByRole('status')).toHaveTextContent('الوحدة من غير جولة دلوقتي.')
    expect(put).toEqual([{ mode: 'layout', layout: 'B2' }, { mode: 'none' }])
  })
})
