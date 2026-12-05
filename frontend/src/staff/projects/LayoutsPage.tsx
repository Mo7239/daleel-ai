// "نماذج الوحدات" of one project (/projects/{code}/layouts, batch T3): each layout is a plan and a 360° per room,
// uploaded as one ZIP. A unit shows the layout that fits it (the same type, bathrooms and finishing) by itself, or
// one chosen on its page. Here: upload one, see it as the customer will, change its name or fit, replace its ZIP
// (the units keep it), or delete it (refused while a unit chose it by hand). The whole team works here.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { ConfirmDialog } from '@/components/ui/ConfirmDialog'
import { Icon } from '@/components/ui/Icon'
import { isApiError, toursApi, unitsDeskApi, type LayoutRow, type UnitChoices } from '@/lib/api'

import { useStaffSession } from '../useStaffSession'
import { LayoutDialog, ZipHelp } from './LayoutDialog'
import { LayoutPreview } from './LayoutPreview'

export function LayoutsPage() {
  const { code = '' } = useParams()
  const { me, auth } = useStaffSession()
  const api = useMemo(() => toursApi(auth.client), [auth.client])
  const desk = useMemo(() => unitsDeskApi(auth.client), [auth.client])
  const [rows, setRows] = useState<LayoutRow[] | null>(null)
  const [choices, setChoices] = useState<UnitChoices | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [editing, setEditing] = useState<LayoutRow | null>(null)
  const [deleting, setDeleting] = useState<LayoutRow | null>(null)
  const [previewing, setPreviewing] = useState<LayoutRow | null>(null)
  const [replacing, setReplacing] = useState<string | null>(null)

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .layouts(code, signal)
        .then((r) => (setRows(r), setError(null)))
        .catch((e: unknown) => !signal?.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب النماذج.')),
    [api, code],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    desk.choices(code).then(setChoices).catch(() => {})
    return () => ctrl.abort()
  }, [load, desk, code])

  const replace = async (row: LayoutRow, file: File) => {
    setReplacing(row.code)
    setNotice(null)
    setError(null)
    try {
      const out = await api.replace(code, row.code, file)
      setNotice(`اتبدّل ملف ${out.code}، ودي النسخة رقم ${out.version}. الوحدات اللي بتعرضه شايفة الجديد.`)
      void load()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نبدّل الملف.')
    } finally {
      setReplacing(null)
    }
  }

  const back = me?.role === 'admin' ? { to: '/projects', label: 'المشاريع' } : { to: '/units', label: 'الوحدات' }
  return (
    <div className="mx-auto max-w-[1300px]">
      <Link to={back.to} className="inline-flex items-center gap-1 text-sm text-muted hover:text-cream">
        <Icon name="chevronStart" size={15} />
        {back.label}
      </Link>
      <div className="mt-3 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">نماذج الوحدات{choices && ` · ${choices.project_ar}`}</h1>
          <p className="mt-1.5 max-w-[720px] text-sm leading-6 text-muted">
            النموذج هو مسقط الشقة وصورة 360 لكل أوضة، والعميل بيلف فيه من صفحة الوحدة. أي وحدة بنفس النوع وعدد الحمامات والتشطيب بتعرضه لوحدها، ولو عايز نموذج تاني لوحدة معينة اختاره من صفحتها.
          </p>
        </div>
        <button type="button" disabled={!choices} onClick={() => (setNotice(null), setAdding(true))} className="inline-flex h-11 cursor-pointer items-center gap-2 rounded-xl bg-bronze px-5 text-sm font-semibold text-on-bronze hover:brightness-105 disabled:opacity-50">
          <Icon name="plus" size={17} />
          ارفع نموذج (ZIP)
        </button>
      </div>

      {notice && (
        <p role="status" className="mt-4 rounded-xl border border-ok/30 bg-ok/8 px-4 py-3 text-sm text-ok-text">
          {notice}
        </p>
      )}
      {error && <Alert className="mt-4">{error}</Alert>}
      {!rows && !error && <p className="py-10 text-center text-muted">بنجيب النماذج…</p>}
      {rows && rows.length === 0 && (
        <div className="mt-5 rounded-2xl border border-dashed border-line-strong px-5 py-10 text-center">
          <p className="font-semibold">لسه مفيش نماذج للمشروع ده</p>
          <p className="mt-1.5 text-sm text-muted">ارفع أول نموذج، والوحدات اللي تطابقه هتعرض الجولة على طول.</p>
          <ZipHelp className="mx-auto mt-5 max-w-[620px] text-start" />
        </div>
      )}
      {rows && rows.length > 0 && (
        <ul className="mt-5 grid gap-3">
          {rows.map((r) => (
            <li key={r.code} className="flex flex-wrap items-center gap-4 rounded-2xl border border-line bg-card p-4">
              <span dir="ltr" className="grid h-14 min-w-14 place-items-center rounded-xl bg-bronze/12 px-3 font-kufi text-lg font-bold text-bronze">
                {r.code}
              </span>
              <div className="min-w-0 flex-1">
                <p className="font-semibold">{r.name}</p>
                <p className="mt-0.5 text-[13px] text-muted">
                  {r.type_ar} · {r.bathrooms} {r.bathrooms === 1 ? 'حمام' : 'حمامات'} · {r.finishing_ar} · حوالي {r.area_m2} م²
                </p>
                <p className="mt-0.5 text-[12.5px] text-faint">
                  {r.rooms} أوض 360 · {r.walk_points} نقطة مشي · {r.units === 0 ? 'مفيش وحدات بتعرضه دلوقتي' : `بيظهر في ${r.units} ${r.units === 1 ? 'وحدة' : 'وحدات'}`} · نسخة {r.version}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button type="button" onClick={() => setPreviewing(r)} aria-label={`معاينة ${r.code}`} className={action}>
                  معاينة
                </button>
                <button type="button" onClick={() => (setNotice(null), setEditing(r))} aria-label={`عدّل ${r.code}`} className={action}>
                  عدّل
                </button>
                <ReplaceButton busy={replacing === r.code} label={`استبدل ملف ${r.code}`} onFile={(f) => void replace(r, f)} />
                <button type="button" onClick={() => (setNotice(null), setDeleting(r))} aria-label={`امسح ${r.code}`} className={`${action} hover:border-late/40 hover:text-late-text`}>
                  امسح
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      {adding && choices && (
        <LayoutDialog
          api={api}
          project={code}
          types={choices.types}
          finishings={choices.finishings}
          maxMb={choices.max_tour_mb ?? 150}
          onClose={() => setAdding(false)}
          onDone={(row) => {
            setAdding(false)
            setNotice(`اترفع ${row.code}: ${row.rooms} أوض 360. ${row.units ? `بيظهر دلوقتي في ${row.units} ${row.units === 1 ? 'وحدة' : 'وحدات'}.` : 'لسه مفيش وحدة مطابقة ليه.'}`)
            void load()
          }}
        />
      )}
      {editing && choices && (
        <LayoutDialog
          api={api}
          project={code}
          types={choices.types}
          finishings={choices.finishings}
          maxMb={choices.max_tour_mb ?? 150}
          editing={editing}
          onClose={() => setEditing(null)}
          onDone={(row) => {
            setEditing(null)
            setNotice(`اتحفظ ${row.code}.`)
            void load()
          }}
        />
      )}
      {previewing && <LayoutPreview api={api} project={code} layout={previewing.code} onClose={() => setPreviewing(null)} />}
      {deleting && (
        <DeleteLayout
          row={deleting}
          onClose={() => setDeleting(null)}
          onDelete={async () => {
            await api.remove(code, deleting.code)
            setDeleting(null)
            setNotice(`اتمسح النموذج ${deleting.code}.`)
            void load()
          }}
        />
      )}
    </div>
  )
}

const action = 'h-9 cursor-pointer rounded-lg border border-line-strong px-3 text-[13px] text-soft hover:border-bronze/50 hover:text-bronze'

function ReplaceButton({ busy, label, onFile }: { busy: boolean; label: string; onFile: (f: File) => void }) {
  const input = useRef<HTMLInputElement>(null)
  return (
    <>
      <button type="button" disabled={busy} onClick={() => input.current?.click()} aria-label={label} className={`${action} disabled:opacity-60`}>
        {busy ? 'بيترفع…' : 'استبدل الملف'}
      </button>
      <input
        ref={input}
        type="file"
        accept=".zip,application/zip"
        hidden
        onChange={(e) => {
          const f = e.target.files?.[0]
          e.target.value = ''
          if (f) onFile(f)
        }}
      />
    </>
  )
}

function DeleteLayout({ row, onClose, onDelete }: { row: LayoutRow; onClose: () => void; onDelete: () => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <ConfirmDialog
      title={`امسح النموذج ${row.code}؟`}
      confirmLabel="امسح النموذج"
      busy={busy}
      error={error}
      onCancel={onClose}
      onConfirm={() => {
        setBusy(true)
        setError(null)
        onDelete().catch((e: unknown) => {
          setError(isApiError(e) ? e.message : 'مقدرناش نمسحه.')
          setBusy(false)
        })
      }}
    >
      {row.units > 0 ? `الجولة هتختفي من ${row.units} ${row.units === 1 ? 'وحدة' : 'وحدات'} بتعرضه دلوقتي.` : 'مفيش وحدات بتعرضه دلوقتي.'} الصور والمسقط بتوعه هيتمسحوا.
    </ConfirmDialog>
  )
}
