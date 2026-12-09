// "موديل المشروع (3D)" (admins, batch M1): a project's 3D model from the outside — one ZIP (masterplan.json + the
// frames of one turn) uploaded, replaced or removed here. What it holds is shown back: its frames, its buildings, and
// how many of the project's listed units it places (and any it names that the project doesn't list). The units'
// statuses and prices are never in it: the site reads them from the database every time.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, masterplanApi, type ApiClient, type MasterplanRow } from '@/lib/api'

import { Modal } from '../Modal'

const MAX_MB = 300

export function MasterplanDialog({ client, project, name, onClose }: { client: ApiClient; project: string; name: string; onClose: () => void }) {
  const api = useMemo(() => masterplanApi(client), [client])
  const [row, setRow] = useState<MasterplanRow | null | undefined>(undefined) // undefined: loading
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [sure, setSure] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .info(project, ctrl.signal)
      .then(setRow)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الموديل.'))
    return () => ctrl.abort()
  }, [api, project])

  const tooBig = !!file && file.size > MAX_MB * 1024 * 1024
  const upload = async () => {
    if (!file) return
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      const next = await api.upload(project, file)
      setRow(next)
      setFile(null)
      setDone(row ? `اتبدّل الموديل (نسخة ${next.version}). الموقع بيعرضه دلوقتي.` : 'اترفع الموديل. الموقع بيعرضه دلوقتي.')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نرفع الموديل. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      await api.remove(project)
      setRow(null)
      setSure(false)
      setDone('اتشال الموديل من الموقع.')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نشيل الموديل.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={`موديل ${name} (3D)`} busy={busy} wide onClose={onClose}>
      {row === undefined && !error && <p className="mt-4 text-sm text-muted">بنجيب الموديل…</p>}
      {row && (
        <div className="mt-4 flex flex-wrap gap-4 rounded-2xl border border-line bg-ink/40 p-3">
          <img src={row.cover_url} alt="" className="aspect-video w-48 rounded-xl object-cover" />
          <dl className="grid flex-1 grid-cols-2 gap-x-4 gap-y-2 text-[13px]">
            <dt className="text-faint">{row.mode === 'views' ? 'الصور' : 'الفريمات'}</dt>
            <dd>{row.mode === 'views' ? `${row.frames} صور ثابتة من فوق` : `${row.frames} (لفة كاملة)`}</dd>
            <dt className="text-faint">العماير</dt>
            <dd dir="ltr" className="text-end">
              {row.buildings.join(' · ')}
            </dd>
            <dt className="text-faint">الوحدات عليه</dt>
            <dd>
              {row.units_placed} من {row.units_total} وحدة معروضة
            </dd>
            <dt className="text-faint">النسخة</dt>
            <dd>{row.version}</dd>
          </dl>
          {row.unknown_units.length > 0 && (
            <p className="w-full text-[12.5px] text-warn-text">
              فيه وحدات في الموديل مش معروضة في المشروع (مش هتظهر): <span dir="ltr">{row.unknown_units.join('، ')}</span>
            </p>
          )}
        </div>
      )}
      {row === null && <p className="mt-4 text-sm leading-7 text-muted">المشروع ده لسه مالوش موديل. ارفعه هنا ويظهر على الموقع في صفحة المشروع والصفحة الرئيسية.</p>}

      <p className="mt-5 text-[13px] text-soft">{row ? 'بدّل الموديل بملف جديد' : 'ملف الموديل (ZIP)'}</p>
      <label className="mt-1.5 flex cursor-pointer items-center gap-3 rounded-xl border border-dashed border-bronze/45 px-3 py-2.5 hover:bg-bronze/5 has-focus-visible:ring-2 has-focus-visible:ring-bronze-line">
        <input type="file" accept=".zip,application/zip" aria-label="ملف الموديل (ZIP)" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="sr-only" />
        <span className="inline-flex h-9 items-center rounded-lg border border-line-strong bg-surface px-3.5 text-sm text-cream">{file ? 'غيّر الملف' : 'اختار الملف'}</span>
        <span dir={file ? 'ltr' : undefined} className="min-w-0 truncate text-sm text-muted">
          {file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} ميجا` : `لحد ${MAX_MB} ميجا`}
        </span>
      </label>
      {tooBig && <p className="mt-1.5 text-[13px] text-late-text">الملف أكبر من {MAX_MB} ميجا.</p>}
      <details className="mt-3 rounded-xl border border-line px-3 py-2 text-[12.5px] leading-6 text-muted">
        <summary className="cursor-pointer text-soft">الـ ZIP فيه إيه؟</summary>
        <p className="mt-1">
          ملف <span dir="ltr">masterplan.json</span> (أماكن العماير والوحدات في كل فريم، بيطلع من برنامج الـ 3D) والفريمات مترقمة: <span dir="ltr">0001.jpg</span>،{' '}
          <span dir="ltr">0002.jpg</span>… أو زي ما Blender بيسميها <span dir="ltr">frame_0001.jpg</span>. كل الفريمات بنفس المقاس، من 12 لـ 240 فريم.
        </p>
        <p className="mt-1">
          أو صور ثابتة للمشروع من فوق (زي VOOM): من 1 لـ 8 صور مترقمة <span dir="ltr">1.jpg</span>، <span dir="ltr">2.jpg</span>… بعرض لحد 8192 بكسل، و<span dir="ltr">masterplan.json</span> فيه حدود كل وحدة في كل صورة. السكريبت <span dir="ltr">pack_views.py</span> بيجهّز الـ ZIP ده من الريندرات، والموقع بيقطّع كل صورة لمربعات علشان تفضل حادة في أي زوم.
        </p>
        <p className="mt-1">حالة كل وحدة وسعرها مش في الملف: الموقع بياخدهم من السيستم على طول.</p>
      </details>

      {error && <Alert className="mt-4">{error}</Alert>}
      {done && <p className="mt-4 rounded-xl bg-ok/10 px-3 py-2 text-[13px] text-ok-text">{done}</p>}

      <div className="mt-5 flex flex-wrap gap-3">
        <Button fit loading={busy && !!file} disabled={!file || tooBig || busy} onClick={() => void upload()}>
          {row ? 'بدّل الموديل' : 'ارفع الموديل'}
        </Button>
        {row && !sure && (
          <Button fit variant="secondary" disabled={busy} onClick={() => setSure(true)}>
            شيل الموديل
          </Button>
        )}
        {row && sure && (
          <Button fit variant="secondary" loading={busy && !file} onClick={() => void remove()}>
            أكيد، شيله من الموقع
          </Button>
        )}
      </div>
    </Modal>
  )
}
