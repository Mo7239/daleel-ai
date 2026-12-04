// "المشاريع" (admins): the list by market, a new project (one market; sale asks for construction + delivery), deleting
// only after typing the name, and the project picker on the documents, units, new-unit and viewings pages.
import { screen, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { ProjectOption, ProjectRow, UnitChoices } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API, MAIN_PROJECT } from '@/test/server'

const SALES = { ...NOUR, must_change_password: false }
const row = (over: Partial<ProjectRow> = {}): ProjectRow => ({
  code: 'DALEEL',
  name: 'دليل',
  developer: 'زاوولف',
  market: 'sale',
  market_ar: 'تمليك',
  governorate: 'cairo',
  governorate_ar: 'القاهرة',
  city: 'القاهرة الجديدة',
  area: 'التجمع الخامس',
  prefix: null,
  example_code: 'A-019',
  state: 'ready',
  state_ar: 'جاهز',
  listings: 200,
  documents: 3,
  main: true,
  can_delete: false,
  delete_blocked_ar: 'ده المشروع الأساسي.',
  ...over,
})
const RIHANA = row({ code: 'RH', name: 'ريحانة', market: 'rent', market_ar: 'إيجار', governorate: 'dakahlia', governorate_ar: 'الدقهلية', city: 'المنصورة', area: 'حي الجامعة', prefix: 'RH', example_code: 'RH-001', state: 'waiting', state_ar: 'مستني مستند', listings: 0, documents: 0, main: false, can_delete: true, delete_blocked_ar: null })
const board = (rows: ProjectRow[]) => ({ rows, counts: { all: rows.length, sale: rows.filter((r) => r.market === 'sale').length, rent: rows.filter((r) => r.market === 'rent').length, land: 0 } })
const RH_OPTION: ProjectOption = { code: 'RH', name: 'ريحانة', market: 'rent', market_ar: 'إيجار', place_ar: 'الدقهلية · المنصورة', ready: false, takes_listings: false, why_not_ar: 'مستني أول مستند عربي', main: false }
const NL_OPTION: ProjectOption = { code: 'NL', name: 'نايل لاندز', market: 'sale', market_ar: 'تمليك', place_ar: 'كفر الشيخ · دسوق', ready: true, takes_listings: true, why_not_ar: null, main: false }

describe('المشاريع', () => {
  it('lists the projects by market, adds one, and deletes one only after its name is typed', async () => {
    let rows = [row()]
    let created: unknown = null
    let removed: unknown = null
    const { user } = renderStaff('/projects', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/projects`, () => HttpResponse.json(board(rows))),
        http.post(`${API}/staff/projects`, async ({ request }) => {
          created = await request.json()
          rows = [...rows, RIHANA]
          return HttpResponse.json(RIHANA, { status: 201 })
        }),
        http.post(`${API}/staff/projects/RH/delete`, async ({ request }) => {
          removed = await request.json()
          rows = rows.filter((r) => r.code !== 'RH')
          return new HttpResponse(null, { status: 204 })
        }),
      ],
    })
    expect(await screen.findByText('A-019')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'مشروع جديد' }))
    const dialog = screen.getByRole('dialog', { name: 'مشروع جديد' })
    const add = within(dialog).getByRole('button', { name: 'أضف المشروع' })
    expect(add).toBeDisabled()
    await user.click(within(dialog).getByRole('button', { name: /إيجار/ }))
    expect(within(dialog).queryByLabelText('حالة المشروع')).not.toBeInTheDocument()
    await user.type(within(dialog).getByLabelText('اسم المشروع'), 'ريحانة')
    await user.type(within(dialog).getByLabelText('المطوّر'), 'شركة الريحان')
    await user.selectOptions(within(dialog).getByLabelText('المحافظة'), 'dakahlia')
    await user.type(within(dialog).getByLabelText('المدينة'), 'المنصورة')
    await user.type(within(dialog).getByLabelText('المنطقة'), 'حي الجامعة')
    await user.type(within(dialog).getByLabelText(/كود الإعلانات/), 'rh')
    expect(add).toBeEnabled()
    await user.click(add)
    expect(await screen.findByRole('status')).toHaveTextContent('اتضاف ريحانة.')
    expect(created).toMatchObject({ market: 'rent', name: 'ريحانة', governorate: 'dakahlia', prefix: 'RH', construction: null })

    await user.click(screen.getByRole('button', { name: /إيجار/ }))
    expect(screen.queryByText('A-019')).not.toBeInTheDocument()
    await user.click(await screen.findByRole('button', { name: 'امسح' }))
    const sure = screen.getByRole('dialog', { name: 'امسح ريحانة' })
    const go = within(sure).getByRole('button', { name: 'امسح نهائي' })
    expect(go).toBeDisabled()
    await user.type(within(sure).getByLabelText('اسم المشروع'), 'ريحانة')
    await user.click(go)
    expect(await screen.findByRole('status')).toHaveTextContent('اتمسح ريحانة.')
    expect(removed).toEqual({ confirm: 'ريحانة' })
  })

  it('a new unit only offers projects that take listings, and a new building is added in place', async () => {
    const asked: (string | null)[] = []
    let buildings = [{ id: 'n1', code: 'A', phase_ar: 'المرحلة الأولى', next_code: 'NL-001' }]
    const choices = (project: string | null): UnitChoices => ({
      project: project ?? 'DALEEL',
      project_ar: project ? 'نايل لاندز' : 'دليل',
      market: 'sale',
      furnishings: [],
      land_uses: [],
      utilities: [],
      papers: [],
      prefix: project ? 'NL' : null,
      next_code: project ? 'NL-001' : null,
      buildings: project ? buildings : [{ id: 'b1', code: 'A', phase_ar: 'المرحلة الأولى', next_code: 'A-201' }],
      types: [{ value: 'apartment_2br', label: 'شقة غرفتين' }],
      views: [{ value: 'pool', label: 'بيسين' }],
      finishings: [{ value: 'fully_finished', label: 'متشطبة' }],
      max_photos: 6,
      max_image_mb: 8,
      max_video_mb: 200,
    })
    let made: unknown = null
    const { user } = renderStaff('/units/new', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT, NL_OPTION, RH_OPTION])),
        http.get(`${API}/staff/units/choices`, ({ request }) => {
          const p = new URL(request.url).searchParams.get('project')
          asked.push(p)
          return HttpResponse.json(choices(p))
        }),
        http.post(`${API}/staff/projects/NL/buildings`, async ({ request }) => {
          made = await request.json()
          buildings = [...buildings, { id: 'n2', code: 'B', phase_ar: 'المرحلة الأولى', next_code: 'NL-001' }]
          return HttpResponse.json({ id: 'n2', code: 'B' }, { status: 201 })
        }),
      ],
    })
    const picker = await screen.findByLabelText('المشروع')
    expect(await within(picker).findByRole('option', { name: /ريحانة · مستني أول مستند عربي/ })).toBeDisabled()
    await user.selectOptions(picker, 'NL')
    expect(await screen.findByText('كفر الشيخ · دسوق')).toBeInTheDocument()
    await screen.findByRole('option', { name: 'A · المرحلة الأولى' })
    expect(asked).toContain('NL')

    await user.click(screen.getByRole('button', { name: 'عمارة جديدة' }))
    await user.type(screen.getByLabelText(/كود العمارة الجديدة/), 'b')
    await user.click(screen.getByRole('button', { name: 'ضيف العمارة' }))
    expect(await screen.findByRole('option', { name: 'B · المرحلة الأولى' })).toBeInTheDocument()
    expect(made).toEqual({ code: 'B' })
    expect(screen.getByLabelText('العمارة')).toHaveValue('n2')
    expect(screen.getByLabelText(/الكود/)).toHaveValue('NL-001')
  })

  it('the units list filters by project; the building filter appears only for one project', async () => {
    const asked: string[] = []
    const { user } = renderStaff('/units', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT, NL_OPTION])),
        http.get(`${API}/staff/units/choices`, () => HttpResponse.json({ project: 'DALEEL', project_ar: 'دليل', prefix: null, next_code: null, buildings: [], types: [], views: [], finishings: [], max_photos: 6, max_image_mb: 8, max_video_mb: 200 })),
        http.get(`${API}/staff/units`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json({ rows: [], total: 0, page: 1, pages: 1, counts: { all: 0, available: 0, reserved: 0, sold: 0 } })
        }),
      ],
    })
    expect(await screen.findByRole('option', { name: 'نايل لاندز · تمليك' })).toBeInTheDocument()
    expect(screen.queryByLabelText('العمارة')).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('المشروع'), 'NL')
    expect(await screen.findByLabelText('العمارة')).toBeInTheDocument()
    expect(asked.at(-1)).toContain('project=NL')
  })

  it("the viewings board shows the chosen project's sales center", async () => {
    const asked: string[] = []
    const strip = { today: '2026-12-02', days: [{ day: '2026-12-02', label_ar: 'الأربع 2 ديسمبر', hint_ar: 'النهارده', closed: false, viewings: 0 }] }
    const { user } = renderStaff('/viewings', {
      as: SALES,
      handlers: [
        http.get(`${API}/staff/projects/options`, () => HttpResponse.json([MAIN_PROJECT, NL_OPTION])),
        http.get(`${API}/staff/viewings`, ({ request }) => (asked.push(new URL(request.url).search), HttpResponse.json(strip))),
        http.get(`${API}/staff/viewings/days/:day`, ({ request }) => {
          asked.push(new URL(request.url).search)
          return HttpResponse.json({ day: '2026-12-02', label_ar: 'الأربع 2 ديسمبر', closed: false, numbers: { total: 0, attended: 0, no_show: 0, pending: 0 }, hours: [] })
        }),
      ],
    })
    await screen.findByRole('button', { name: /النهارده/ })
    await user.selectOptions(await screen.findByLabelText('المشروع'), 'NL')
    await screen.findByRole('button', { name: /النهارده/ })
    await user.click(screen.getByRole('button', { name: /النهارده/ }))
    expect(asked).toContain('?project=NL')
  })
})
