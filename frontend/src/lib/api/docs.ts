// The admin dashboard's "المستندات" (/api/v1/staff/docs). Shapes mirror backend services/docs_desk.py.
import type { ApiClient } from './client'

export type DocKind = 'searchable' | 'reference' | 'internal'

/** Where a preparation is: read (pages + splitting) · embed (done of total chunks) · activate. */
export type DocStep = { step: 'read' | 'embed' | 'activate'; done: number; total: number }
export type DocLive = { version_no: number; label: string; chunks: number; since_ar: string }
export type DocPending = { version_no: number; label: string; state: 'processing' | 'failed' | 'waiting'; error_ar: string | null; progress: DocStep | null }
export type DocRow = { code: string; title: string; kind: DocKind; live: DocLive | null; pending: DocPending | null; stopped: boolean; updated_ar: string }
/** `working`: a version is being prepared → the page asks again every few seconds. */
export type DocsBoard = { project: string; project_ar: string; rows: DocRow[]; counts: Record<DocKind, number>; working: boolean }

export type DocVersionState = 'live' | 'processing' | 'failed' | 'waiting' | 'ended' | 'rejected'
export type DocVersion = {
  version_no: number
  label: string
  state: DocVersionState
  state_ar: string
  chunks: number
  uploaded_by: string | null
  created_ar: string
  issue_ar: string | null
  valid_ar: string
  error_ar: string | null
  progress: DocStep | null
  can_retry: boolean
  can_discard: boolean
}
export type DocDetail = { code: string; title: string; kind: DocKind; kind_ar: string; versions: DocVersion[]; can_search: boolean; can_stop: boolean; working: boolean }

/** The checks of an uploaded PDF, before it becomes a version. `upload_id` goes back in `DocUpload`. */
export type DocInspection = { upload_id: string; file_name: string; pages: number; size_kb: number; has_text: boolean; arabic: boolean; duplicate_ar: string | null; snippet: string }

/** Input: a version of an existing document (`code`) or of a new one (`title` + `kind`). Dates are YYYY-MM-DD. */
export type DocUpload = {
  upload_id: string
  file_name: string
  code?: string | null
  title?: string | null
  kind?: DocKind | null
  label: string
  issue_date?: string | null
  valid_until?: string | null
  confirmed: boolean
}
export type DocUploaded = { code: string; version_no: number; ingest: boolean }
export type DocHit = { page: number | null; section: string | null; text: string; score: number }

export const KIND_AR: Record<DocKind, string> = { searchable: 'دليل بيرد منها', reference: 'أرقامها من قاعدة البيانات', internal: 'داخلية' }

/** Every call works on ONE project's documents (`project`: its code; null → the main project). */
export function docsApi(api: ApiClient, project: string | null = null) {
  const q = project ? `?project=${encodeURIComponent(project)}` : ''
  const one = (code: string, action = '') => `/staff/docs/${encodeURIComponent(code)}${action}${q}`
  const version = (code: string, no: number, action: string) => one(code, `/versions/${no}${action}`)
  return {
    board: (signal?: AbortSignal) => api.get<DocsBoard>(`/staff/docs${q}`, { auth: true, signal }),
    inspect: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      return api.post<DocInspection>(`/staff/docs/inspect${q}`, form, { auth: true })
    },
    upload: (body: DocUpload) => api.post<DocUploaded>(`/staff/docs${q}`, body, { auth: true }),
    detail: (code: string, signal?: AbortSignal) => api.get<DocDetail>(one(code), { auth: true, signal }),
    search: (code: string, q: string) => api.post<{ hits: DocHit[] }>(one(code, '/search'), { q }, { auth: true }),
    stop: (code: string, confirm: string) => api.post<DocDetail>(one(code, '/stop'), { confirm }, { auth: true }),
    /** Gone for good (versions, chunks, vectors, uploaded files); the same file can be uploaded again. */
    remove: (code: string, confirm: string) => api.post<void>(one(code, '/delete'), { confirm }, { auth: true }),
    retry: (code: string, no: number) => api.post<DocUploaded>(version(code, no, '/retry'), undefined, { auth: true }),
    discard: (code: string, no: number) => api.post<DocDetail>(version(code, no, '/discard'), undefined, { auth: true }),
    /** The PDF itself, as a blob (it needs the sign-in, so it can't be a plain link). */
    file: async (code: string, no: number) => (await api.open('GET', version(code, no, '/file'), { auth: true, accept: 'application/pdf' })).blob(),
  }
}

export type DocsApi = ReturnType<typeof docsApi>
