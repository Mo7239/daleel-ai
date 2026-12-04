// "المستندات" (admins only): the files Daleel answers from, in three groups — Daleel answers from it · its numbers
// come from the database · internal. Each row: the live version, its chunks, and a newer version being prepared
// (with its steps) or one that failed (old one still live). While anything is being prepared the page asks again
// every few seconds. "ارفع مستند" opens the upload: checks first, then the admin's confirmation. Each project has its
// own documents: the picker at the top chooses whose (?project=; none → the main project) — batch P1.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Icon } from '@/components/ui/Icon'
import { docsApi, isApiError, KIND_AR, type DocKind, type DocRow, type DocsBoard } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useStaffSession } from '../useStaffSession'
import { Pill, Progress } from './bits'
import { POLL_MS } from './helpers'
import { ProjectPicker } from '../projects/ProjectPicker'
import { useProjectParam, withProject } from '../projects/projectParam'
import { UploadDialog } from './UploadDialog'

const KINDS: DocKind[] = ['searchable', 'reference', 'internal']

export function DocsPage() {
  const { me, auth } = useStaffSession()
  const [project, setProject] = useProjectParam()
  const api = useMemo(() => docsApi(auth.client, project), [auth.client, project])
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const kind = (KINDS.find((k) => k === params.get('kind')) ?? 'searchable') as DocKind
  const [board, setBoard] = useState<DocsBoard | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .board(signal)
        .then((b) => (setBoard(b), setError(null)))
        .catch((e: unknown) => !signal?.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب المستندات.')),
    [api],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    return () => ctrl.abort()
  }, [load])
  useEffect(() => {
    if (!board?.working) return
    const id = setTimeout(() => void load(), POLL_MS)
    return () => clearTimeout(id)
  }, [board, load])

  if (me && me.role !== 'admin') return <Navigate to="/" replace />
  const rows = board?.rows.filter((r) => r.kind === kind) ?? []

  return (
    <div className="mx-auto max-w-[1300px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">المستندات</h1>
          <p className="mt-1.5 text-sm text-muted">الملفات اللي دليل بيرد منها. النسخة الجديدة بتفضل القديمة شغالة لحد ما تخلص تجهيز.</p>
        </div>
        <button type="button" onClick={() => setUploading(true)} className="inline-flex h-11 cursor-pointer items-center gap-2 rounded-xl bg-bronze px-5 text-sm font-semibold text-on-bronze hover:brightness-105">
          <Icon name="plus" size={17} />
          ارفع مستند
        </button>
      </div>
      <ProjectPicker value={project} onChange={(code) => (setBoard(null), setProject(code))} className="mt-5" />
      <p className="mt-2 text-[12.5px] text-faint">دليل بيرد على أسئلة إعلانات المشروع ده من مستندات المشروع ده وبس.</p>
      <nav aria-label="نوع المستند" className="mt-5 flex flex-wrap gap-2">
        {KINDS.map((k) => (
          <button key={k} type="button" aria-pressed={k === kind} onClick={() => {
              const p = new URLSearchParams(params)
              if (k === 'searchable') p.delete('kind')
              else p.set('kind', k)
              setParams(p, { replace: true })
            }} className={cx('flex h-10 cursor-pointer items-center gap-2 rounded-xl border px-4 text-sm', k === kind ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
            {KIND_AR[k]}
            <span className="text-[12px] opacity-70">{board?.counts[k] ?? ''}</span>
          </button>
        ))}
      </nav>
      {kind === 'reference' && <p className="mt-3 text-[13px] text-muted">دي ورق مرجعي بس: دليل مش بيقرا منها، والأرقام بتتغير من صفحة الأسعار.</p>}
      {kind === 'internal' && <p className="mt-3 text-[13px] text-muted">للفريق بس: دليل عمره ما بيقرا منها ولا بيذكرها للعميل.</p>}
      {error && <Alert className="mt-5">{error}</Alert>}

      {board && rows.length === 0 && <p className="mt-4 rounded-2xl border border-dashed border-line-strong px-5 py-12 text-center text-sm text-muted">مفيش مستندات هنا.</p>}
      {rows.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-2xl border border-line bg-card">
          <table className="w-full min-w-[820px] text-sm">
            <thead className="text-[12.5px] text-muted">
              <tr className="border-b border-line">
                {['الكود', 'المستند', 'النسخة الشغالة', 'القطع', 'الحالة', 'آخر تحديث'].map((h) => (
                  <th key={h} className="px-5 py-3 text-start font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.code} onClick={() => void navigate(`/docs/${r.code}${withProject(project)}`)} className="cursor-pointer border-b border-line/60 last:border-0 hover:bg-cream/3">
                  <td className="px-5 py-3.5 font-semibold">
                    <Link to={`/docs/${r.code}${withProject(project)}`} onClick={(e) => e.stopPropagation()} dir="ltr" className="hover:text-bronze">
                      {r.code}
                    </Link>
                  </td>
                  <td className="px-5">{r.title}</td>
                  <td className="px-5">{r.live?.label ?? '—'}</td>
                  <td className="px-5 text-soft">{r.kind === 'searchable' && r.live ? r.live.chunks : '—'}</td>
                  <td className="w-[34%] px-5 py-3">
                    <RowState row={r} />
                  </td>
                  <td className="px-5 text-[13px] text-muted">{r.updated_ar}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {uploading && board && (
        <UploadDialog
          docs={board.rows}
          onClose={() => setUploading(false)}
          onDone={(code) => {
            setUploading(false)
            void navigate(`/docs/${code}${withProject(project)}`)
          }}
        />
      )}
    </div>
  )
}

function RowState({ row }: { row: DocRow }) {
  const p = row.pending
  const still = row.live ? <span className="text-[12px] text-faint">{row.live.label} لسه شغالة</span> : null
  if (p?.state === 'processing')
    return (
      <span className="flex flex-col gap-1.5">
        <span className="flex items-center gap-2">
          <Pill tone="warn">{`نسخة ${p.label} بتتجهز`}</Pill>
          {still}
        </span>
        <Progress step={p.progress} />
      </span>
    )
  if (p?.state === 'failed')
    return (
      <span className="flex flex-col gap-1">
        <span className="flex items-center gap-2">
          <Pill tone="bad">{`نسخة ${p.label} فشلت`}</Pill>
          {still}
        </span>
        {p.error_ar && <span className="text-[12px] text-muted">{p.error_ar}</span>}
      </span>
    )
  if (p?.state === 'waiting')
    return (
      <span className="flex items-center gap-2">
        <Pill tone="warn">{`نسخة ${p.label} مستنية تجهيز`}</Pill>
        {still}
      </span>
    )
  if (row.live) return <Pill tone="ok">شغال</Pill>
  return <Pill tone="dim">{row.stopped ? 'متوقف' : 'مفيش نسخة شغالة'}</Pill>
}
