// "المستندات": the board's groups with a version being prepared, a new document from a checked PDF (the admin's
// confirmation is required), a scanned PDF refused before submitting, and one document's page: retrying a failed
// version, trying a question, stopping it only with its code typed. Admins only.
import { screen, waitFor, within } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { describe, expect, it } from 'vitest'

import type { DocDetail, DocInspection, DocsBoard } from '@/lib/api'
import { ADMIN, NOUR, renderStaff } from '@/test/renderStaff'
import { API } from '@/test/server'

const board: DocsBoard = {
  project: 'DALEEL', project_ar: 'دليل',
  rows: [
    { code: 'EXT-03', title: 'الأسئلة الشائعة', kind: 'searchable', live: { version_no: 1, label: '1.0', chunks: 58, since_ar: '1 يوليو' }, pending: null, stopped: false, updated_ar: '1 يوليو' },
    { code: 'EXT-05', title: 'حالة الإنشاء ومواعيد التسليم', kind: 'searchable', live: { version_no: 2, label: '1.2', chunks: 19, since_ar: '1 أكتوبر' }, pending: { version_no: 3, label: '1.3', state: 'processing', error_ar: null, progress: { step: 'embed', done: 16, total: 23 } }, stopped: false, updated_ar: 'النهارده' },
    { code: 'EXT-07', title: 'قايمة الأسعار', kind: 'reference', live: { version_no: 1, label: '1.0', chunks: 0, since_ar: '1 يوليو' }, pending: null, stopped: false, updated_ar: '1 يوليو' },
  ],
  counts: { searchable: 2, reference: 1, internal: 0 },
  working: true,
}
const inspection = (over: Partial<DocInspection> = {}): DocInspection => ({ upload_id: 'a'.repeat(64), file_name: 'maintenance.pdf', pages: 4, size_kb: 820, has_text: true, arabic: true, duplicate_ar: null, snippet: 'دليل الصيانة بعد التسليم', ...over })
const detail = (over: Partial<DocDetail> = {}): DocDetail => ({
  code: 'EXT-05',
  title: 'حالة الإنشاء ومواعيد التسليم',
  kind: 'searchable',
  kind_ar: 'دليل بيرد منها',
  versions: [
    { version_no: 3, label: '1.3', state: 'failed', state_ar: 'فشلت', chunks: 0, uploaded_by: 'محمد واصف', created_ar: 'النهارده', issue_ar: null, valid_ar: 'مفتوح', error_ar: 'حصلت مشكلة في الاتصال بـ OpenAI أو Qdrant. جرّب تاني.', progress: null, can_retry: true, can_discard: true },
    { version_no: 2, label: '1.2', state: 'live', state_ar: 'شغالة', chunks: 19, uploaded_by: 'محمد واصف', created_ar: '1 أكتوبر', issue_ar: null, valid_ar: 'مفتوح', error_ar: null, progress: null, can_retry: false, can_discard: false },
  ],
  can_search: true,
  can_stop: true,
  working: false,
  ...over,
})

describe('المستندات', () => {
  it('shows the groups and a version being prepared while the old one stays live', async () => {
    const { user } = renderStaff('/docs', { as: ADMIN, handlers: [http.get(`${API}/staff/docs`, () => HttpResponse.json(board))] })
    const row = (await screen.findByText('حالة الإنشاء ومواعيد التسليم')).closest('tr')!
    expect(within(row).getByText('نسخة 1.3 بتتجهز')).toBeInTheDocument()
    expect(within(row).getByText('1.2 لسه شغالة')).toBeInTheDocument()
    expect(within(row).getByText(/الفهرسة 16 من 23/)).toBeInTheDocument()
    expect(screen.queryByText('قايمة الأسعار')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /أرقامها من قاعدة البيانات/ }))
    expect(await screen.findByText('قايمة الأسعار')).toBeInTheDocument()
  })

  it('uploads a new document after the checks and the confirmation', async () => {
    let sent: Record<string, unknown> = {}
    const { user, router } = renderStaff('/docs', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/docs`, () => HttpResponse.json({ ...board, working: false })),
        http.post(`${API}/staff/docs/inspect`, () => HttpResponse.json(inspection())),
        http.post(`${API}/staff/docs`, async ({ request }) => ((sent = (await request.json()) as Record<string, unknown>), HttpResponse.json({ code: 'EXT-19', version_no: 1, ingest: true }, { status: 201 }))),
        http.get(`${API}/staff/docs/EXT-19`, () => HttpResponse.json(detail({ code: 'EXT-19', title: 'دليل الصيانة', versions: [], can_search: false, can_stop: false }))),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'ارفع مستند' }))
    const dialog = screen.getByRole('dialog', { name: 'ارفع مستند' })
    await user.click(within(dialog).getByRole('button', { name: 'مستند جديد' }))
    await user.type(within(dialog).getByLabelText('عنوان المستند'), 'دليل الصيانة')
    await user.upload(within(dialog).getByLabelText('ملف PDF'), new File(['%PDF-1.4'], 'maintenance.pdf', { type: 'application/pdf' }))
    expect(await within(dialog).findByText('✓ النص بيتقري (مش صور)')).toBeInTheDocument()
    expect(within(dialog).getByLabelText('رقم النسخة')).toHaveValue('1.0')
    const send = within(dialog).getByRole('button', { name: 'نزّلها لدليل' })
    expect(send).toBeDisabled()
    await user.click(within(dialog).getByRole('checkbox'))
    await user.click(send)
    await screen.findByRole('heading', { name: /دليل الصيانة/ })
    expect(router.state.location.pathname).toBe('/docs/EXT-19')
    expect(sent).toMatchObject({ upload_id: 'a'.repeat(64), title: 'دليل الصيانة', kind: 'searchable', label: '1.0', confirmed: true, issue_date: null, valid_until: null })
  })

  it('refuses a scanned PDF for a document Daleel answers from', async () => {
    const { user } = renderStaff('/docs', {
      as: ADMIN,
      handlers: [http.get(`${API}/staff/docs`, () => HttpResponse.json({ ...board, working: false })), http.post(`${API}/staff/docs/inspect`, () => HttpResponse.json(inspection({ has_text: false, arabic: false, snippet: '' })))],
    })
    await user.click(await screen.findByRole('button', { name: 'ارفع مستند' }))
    const dialog = screen.getByRole('dialog', { name: 'ارفع مستند' })
    await user.upload(within(dialog).getByLabelText('ملف PDF'), new File(['%PDF-1.4'], 'scan.pdf', { type: 'application/pdf' }))
    expect(await within(dialog).findByText(/الـ OCR لسه مش متاح/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('checkbox'))
    expect(within(dialog).getByRole('button', { name: 'نزّلها لدليل' })).toBeDisabled()
  })

  it('retries a failed version, tries a question and stops the document with its code typed', async () => {
    let retried = false
    let stopped = ''
    const { user } = renderStaff('/docs/EXT-05', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/docs/EXT-05`, () => HttpResponse.json(detail())),
        http.post(`${API}/staff/docs/EXT-05/versions/3/retry`, () => ((retried = true), HttpResponse.json({ code: 'EXT-05', version_no: 3, ingest: true }, { status: 202 }))),
        http.post(`${API}/staff/docs/EXT-05/search`, () => HttpResponse.json({ hits: [{ page: 3, section: 'مواعيد التسليم', text: 'عمارة B: التسليم المتوقع الربع الثاني من 2027', score: 0.82 }] })),
        http.post(`${API}/staff/docs/EXT-05/stop`, async ({ request }) => ((stopped = ((await request.json()) as { confirm: string }).confirm), HttpResponse.json(detail({ can_search: false, can_stop: false })))),
      ],
    })
    expect(await screen.findByText(/حصلت مشكلة في الاتصال/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'جرّب تاني' }))
    expect(retried).toBe(true)

    await user.type(screen.getByLabelText('السؤال'), 'امتى تسليم عمارة B؟')
    await user.click(screen.getByRole('button', { name: 'دوّر' }))
    expect(await screen.findByText(/الربع الثاني من 2027/)).toBeInTheDocument()
    expect(screen.getByText('صفحة 3 · مواعيد التسليم')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'وقّف المستند' }))
    const ask = screen.getByRole('alertdialog')
    await user.type(within(ask).getByLabelText(/علشان تأكد/), 'EXT-05')
    await user.click(within(ask).getByRole('button', { name: 'وقّفه' }))
    expect(stopped).toBe('EXT-05')
    expect(screen.queryByRole('region', { name: 'جرّب سؤال' })).not.toBeInTheDocument()
  })

  it('deletes a document for good with its code typed, back to the list', async () => {
    let removed = ''
    const { user, router } = renderStaff('/docs/EXT-05', {
      as: ADMIN,
      handlers: [
        http.get(`${API}/staff/docs/EXT-05`, () => HttpResponse.json(detail())),
        http.get(`${API}/staff/docs`, () => HttpResponse.json({ ...board, working: false })),
        http.post(`${API}/staff/docs/EXT-05/delete`, async ({ request }) => ((removed = ((await request.json()) as { confirm: string }).confirm), new HttpResponse(null, { status: 204 }))),
      ],
    })
    await user.click(await screen.findByRole('button', { name: 'امسح المستند' }))
    const ask = screen.getByRole('alertdialog')
    await user.type(within(ask).getByLabelText(/علشان تأكد/), 'EXT-05')
    await user.click(within(ask).getByRole('button', { name: 'امسحه نهائي' }))
    await waitFor(() => expect(router.state.location.pathname).toBe('/docs'))
    expect(removed).toBe('EXT-05')
  })

  it('is for admins only', async () => {
    const { router } = renderStaff('/docs', { as: { ...NOUR, must_change_password: false } })
    await waitFor(() => expect(router.state.location.pathname).toBe('/'))
    expect(screen.queryByRole('link', { name: 'المستندات' })).not.toBeInTheDocument()
  })
})
