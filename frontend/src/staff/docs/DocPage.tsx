// One document (admins only): its versions (live · being prepared with its steps · failed with why · ended), the
// PDF of each, "جرّب تاني" / "امسح النسخة" for a version that never went live, a new version, stopping it (the code
// typed again), and "جرّب سؤال": a question searched inside the live version — the passages the agent would read,
// with their page (one embedding, the agent isn't called). "امسح المستند" removes it for good (code typed again),
// so the very same file can be uploaded again later.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { docsApi, isApiError, type DocDetail, type DocHit, type DocRow, type DocVersion } from '@/lib/api'
import { cx } from '@/lib/cx'

import { useProjectParam, withProject } from '../projects/projectParam'
import { useStaffSession } from '../useStaffSession'
import { Pill, Progress } from './bits'
import { openBlob, POLL_MS } from './helpers'
import { UploadDialog } from './UploadDialog'

const STATE_TONE: Record<DocVersion['state'], 'ok' | 'warn' | 'bad' | 'dim'> = { live: 'ok', processing: 'warn', waiting: 'warn', failed: 'bad', ended: 'dim', rejected: 'dim' }
const FAILED = 'مقدرناش نكمل دلوقتي. جرّب تاني.'

export function DocPage() {
  const { code = '' } = useParams()
  const navigate = useNavigate()
  const { me, auth } = useStaffSession()
  const [project] = useProjectParam()                     // whose document (batch P1)
  const api = useMemo(() => docsApi(auth.client, project), [auth.client, project])
  const [doc, setDoc] = useState<DocDetail | null>(null)
  const [rows, setRows] = useState<DocRow[]>([])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [ask, setAsk] = useState<{ kind: 'discard'; version: DocVersion } | { kind: 'stop' | 'delete' } | null>(null)
  const [typed, setTyped] = useState('')
  const [askError, setAskError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<DocHit[] | null>(null)
  const [searching, setSearching] = useState(false)

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .detail(code, signal)
        .then((d) => (setDoc(d), setError(null)))
        .catch((e: unknown) => !signal?.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب المستند.')),
    [api, code],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    return () => ctrl.abort()
  }, [load])
  useEffect(() => {
    if (!doc?.working) return
    const id = setTimeout(() => void load(), POLL_MS)
    return () => clearTimeout(id)
  }, [doc, load])

  if (me && me.role !== 'admin') return <Navigate to="/" replace />

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    try {
      await action()
      await load()
    } catch (e) {
      setError(isApiError(e) ? e.message : FAILED)
    } finally {
      setBusy(false)
    }
  }
  const confirm = async () => {
    if (!ask) return
    setBusy(true)
    setAskError(null)
    try {
      if (ask.kind === 'delete') {
        await api.remove(code, typed)
        void navigate(`/docs${withProject(project)}`, { replace: true })
        return
      }
      setDoc(ask.kind === 'discard' ? await api.discard(code, ask.version.version_no) : await api.stop(code, typed))
      setAsk(null)
      setTyped('')
      setHits(null)
    } catch (e) {
      setAskError(isApiError(e) ? e.message : FAILED)
    } finally {
      setBusy(false)
    }
  }
  const search = async () => {
    if (q.trim().length < 3) return
    setSearching(true)
    setError(null)
    try {
      setHits((await api.search(code, q.trim())).hits)
    } catch (e) {
      setError(isApiError(e) ? e.message : FAILED)
    } finally {
      setSearching(false)
    }
  }
  const newVersion = async () => {
    try {
      setRows((await api.board()).rows)
      setUploading(true)
    } catch (e) {
      setError(isApiError(e) ? e.message : FAILED)
    }
  }

  return (
    <div className="mx-auto max-w-[1100px]">
      <Link to={`/docs${withProject(project)}`} className="text-sm text-muted hover:text-cream">
        المستندات
      </Link>
      {error && <Alert className="mt-4">{error}</Alert>}
      {doc && (
        <>
          <div className="mt-2 flex flex-wrap items-end justify-between gap-4">
            <div>
              <h1 className="font-kufi text-[26px] font-bold">
                <bdi dir="ltr">{doc.code}</bdi> · {doc.title}
              </h1>
              <p className="mt-1.5 text-sm text-muted">{doc.kind_ar}</p>
            </div>
            <div className="flex gap-3">
              <Button fit variant="secondary" disabled={doc.working} onClick={() => void newVersion()}>
                ارفع نسخة جديدة
              </Button>
              {doc.can_stop && (
                <Button fit variant="danger" disabled={doc.working} onClick={() => (setAsk({ kind: 'stop' }), setAskError(null))}>
                  وقّف المستند
                </Button>
              )}
              <Button fit variant="danger" disabled={doc.working} onClick={() => (setAsk({ kind: 'delete' }), setAskError(null), setTyped(''))}>
                امسح المستند
              </Button>
            </div>
          </div>

          <section aria-label="النسخ" className="mt-6 flex flex-col gap-2">
            {doc.versions.map((v) => (
              <article key={v.version_no} className={cx('rounded-xl border px-4 py-3', v.state === 'live' ? 'border-ok/30 bg-ok/4' : 'border-line bg-card')}>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <span className="flex items-center gap-3">
                    <b>نسخة {v.label}</b>
                    <Pill tone={STATE_TONE[v.state]}>{v.state_ar}</Pill>
                  </span>
                  <span className="flex flex-wrap items-center gap-x-3 text-[12.5px] text-muted">
                    {doc.kind === 'searchable' && v.chunks > 0 && <span>{v.chunks} قطعة</span>}
                    <span>
                      اترفعت {v.created_ar}
                      {v.uploaded_by ? ` · ${v.uploaded_by}` : ''}
                    </span>
                    <span>{v.valid_ar === 'مفتوح' ? 'صلاحيتها مفتوحة' : `صالحة ${v.valid_ar}`}</span>
                    <button type="button" onClick={() => void run(async () => openBlob(await api.file(code, v.version_no)))} className="cursor-pointer text-bronze">
                      افتح الملف
                    </button>
                  </span>
                </div>
                {v.state === 'processing' && (
                  <div className="mt-3">
                    <Progress step={v.progress} />
                  </div>
                )}
                {v.error_ar && <p className="mt-2 text-[13px] text-late-text">{v.error_ar}</p>}
                {(v.can_retry || v.can_discard) && (
                  <div className="mt-3 flex gap-3">
                    {v.can_retry && (
                      <Button fit loading={busy} onClick={() => void run(() => api.retry(code, v.version_no))}>
                        جرّب تاني
                      </Button>
                    )}
                    {v.can_discard && (
                      <Button fit variant="secondary" disabled={busy} onClick={() => (setAsk({ kind: 'discard', version: v }), setAskError(null))}>
                        امسح النسخة
                      </Button>
                    )}
                  </div>
                )}
              </article>
            ))}
          </section>

          {doc.can_search && (
            <section aria-label="جرّب سؤال" className="mt-8 rounded-2xl border border-line bg-card p-5">
              <h2 className="font-semibold">جرّب سؤال</h2>
              <p className="mt-1 text-[13px] text-muted">بيدور في النسخة الشغالة بس، ويوريك القطع اللي دليل هيقرا منها. مش بيكلّم دليل.</p>
              <form onSubmit={(e) => (e.preventDefault(), void search())} className="mt-3 flex gap-2">
                <input aria-label="السؤال" value={q} maxLength={300} onChange={(e) => setQ(e.target.value)} placeholder="مثلاً: امتى تسليم عمارة B؟" className="h-11 flex-1 rounded-xl border border-line-strong bg-ink/40 px-3 text-sm outline-none focus:border-bronze/60" />
                <Button fit type="submit" loading={searching} disabled={q.trim().length < 3}>
                  دوّر
                </Button>
              </form>
              {hits && hits.length === 0 && <p className="mt-3 text-sm text-muted">ملقيناش حاجة قريبة من السؤال ده.</p>}
              {hits && hits.length > 0 && (
                <ol className="mt-3 flex flex-col gap-2">
                  {hits.map((h, i) => (
                    <li key={i} className="rounded-xl border border-line px-4 py-3">
                      <div className="flex justify-between gap-3 text-[12px] text-muted">
                        <span>
                          {h.page ? `صفحة ${h.page}` : ''}
                          {h.section ? ` · ${h.section}` : ''}
                        </span>
                        <span dir="ltr">{h.score.toFixed(2)}</span>
                      </div>
                      <p className="mt-1 text-[13.5px] leading-6 whitespace-pre-line text-soft">{h.text}</p>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          )}
        </>
      )}

      {ask?.kind === 'discard' && (
        <ConfirmDialog title={`تمسح نسخة ${ask.version.label}؟`} confirmLabel="امسحها" busy={busy} error={askError} onConfirm={() => void confirm()} onCancel={() => setAsk(null)}>
          النسخة دي عمرها ما اشتغلت، وهتختفي من القايمة. النسخة الشغالة مش هتتأثر.
        </ConfirmDialog>
      )}
      {ask?.kind === 'stop' && doc && (
        <ConfirmDialog title={`توقف ${doc.code}؟`} confirmLabel="وقّفه" busy={busy} error={askError} onConfirm={() => void confirm()} onCancel={() => (setAsk(null), setTyped(''))}>
          <p>دليل هيبطل يرد منه فوراً. علشان يرجع لازم ترفع نسخة جديدة.</p>
          <label className="mt-3 block text-[12.5px] text-muted">
            اكتب <bdi dir="ltr">{doc.code}</bdi> علشان تأكد
            <input value={typed} dir="ltr" onChange={(e) => setTyped(e.target.value)} className="mt-1.5 h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60" />
          </label>
        </ConfirmDialog>
      )}
      {ask?.kind === 'delete' && doc && (
        <ConfirmDialog title={`تمسح ${doc.code} نهائي؟`} confirmLabel="امسحه نهائي" busy={busy} error={askError} onConfirm={() => void confirm()} onCancel={() => (setAsk(null), setTyped(''))}>
          <p>هيتمسح المستند وكل نسخه والقطع بتاعته وملفاته، ودليل هيبطل يرد منه. تقدر ترفع نفس الملف تاني بعد كده.</p>
          <label className="mt-3 block text-[12.5px] text-muted">
            اكتب <bdi dir="ltr">{doc.code}</bdi> علشان تأكد
            <input value={typed} dir="ltr" onChange={(e) => setTyped(e.target.value)} className="mt-1.5 h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60" />
          </label>
        </ConfirmDialog>
      )}
      {uploading && doc && (
        <UploadDialog
          docs={rows}
          preset={doc.code}
          onClose={() => setUploading(false)}
          onDone={() => {
            setUploading(false)
            setHits(null)
            void load()
          }}
        />
      )}
    </div>
  )
}
