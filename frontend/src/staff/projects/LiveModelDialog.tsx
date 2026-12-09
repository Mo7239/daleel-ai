// "الموديل الحي (3D)" (admins, batch M3): a project's live 3D model — one ZIP as the 3D pipeline exports it (data.json,
// the .glb models, the sky, the textures) uploaded, replaced or removed here. What it holds is shown back: its size,
// its buildings, and how many of the project's listed units it places (and any unit or building it names that the
// project doesn't have). The units' statuses and prices are never in it: the site reads them from the database.
import { useEffect, useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, masterplanApi, type ApiClient, type LiveModelRow } from '@/lib/api'

import { Modal } from '../Modal'

const MAX_MB = 300

export function LiveModelDialog({ client, project, name, onClose }: { client: ApiClient; project: string; name: string; onClose: () => void }) {
  const api = useMemo(() => masterplanApi(client), [client])
  const [row, setRow] = useState<LiveModelRow | null | undefined>(undefined) // undefined: loading
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  const [sure, setSure] = useState(false)

  useEffect(() => {
    const ctrl = new AbortController()
    api
      .liveInfo(project, ctrl.signal)
      .then(setRow)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الموديل الحي.'))
    return () => ctrl.abort()
  }, [api, project])

  const tooBig = !!file && file.size > MAX_MB * 1024 * 1024
  const upload = async () => {
    if (!file) return
    setBusy(true)
    setError(null)
    setDone(null)
    try {
      const next = await api.liveUpload(project, file)
      setRow(next)
      setFile(null)
      setDone(row ? `اتبدّل الموديل الحي (نسخة ${next.version}). الموقع بيعرضه دلوقتي.` : 'اترفع الموديل الحي. الموقع بيعرضه دلوقتي.')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نرفع الموديل الحي. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const remove = async () => {
    setBusy(true)
    setError(null)
    try {
      await api.liveRemove(project)
      setRow(null)
      setSure(false)
      setDone('اتشال الموديل الحي من الموقع.')
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نشيل الموديل الحي.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={`الموديل الحي لـ ${name} (3D)`} busy={busy} wide onClose={onClose}>
      {row === undefined && !error && <p className="mt-4 text-sm text-muted">بنجيب الموديل الحي…</p>}
      {row && (
        <div className="mt-4 rounded-2xl border border-line bg-ink/40 p-4">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-[13px] sm:grid-cols-4">
            <dt className="text-faint">الحجم</dt>
            <dd>
              {row.size_mb} ميجا · {row.files} ملف
            </dd>
            <dt className="text-faint">العماير</dt>
            <dd dir="ltr" className="text-end sm:text-start">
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
            <p className="mt-3 text-[12.5px] text-warn-text">
              فيه وحدات في الموديل مش معروضة في المشروع (مش هتظهر): <span dir="ltr">{row.unknown_units.join('، ')}</span>
            </p>
          )}
          {row.unknown_buildings.length > 0 && (
            <p className="mt-2 text-[12.5px] text-warn-text">
              فيه عماير في الموديل مش في المشروع (الضغط عليها مش هيفتح حاجة): <span dir="ltr">{row.unknown_buildings.join('، ')}</span>
            </p>
          )}
        </div>
      )}
      {row === null && (
        <p className="mt-4 text-sm leading-7 text-muted">
          المشروع ده لسه مالوش موديل حي. ارفعه هنا وصفحة المشروع تفتح بيه: العميل يتحرك جوه المشروع بحرية ويدوس على أي وحدة على الواجهة. الأجهزة الضعيفة بتشوف صور اللفة بداله.
        </p>
      )}

      <p className="mt-5 text-[13px] text-soft">{row ? 'بدّل الموديل الحي بملف جديد' : 'ملف الموديل الحي (ZIP)'}</p>
      <label className="mt-1.5 flex cursor-pointer items-center gap-3 rounded-xl border border-dashed border-bronze/45 px-3 py-2.5 hover:bg-bronze/5 has-focus-visible:ring-2 has-focus-visible:ring-bronze-line">
        <input type="file" accept=".zip,application/zip" aria-label="ملف الموديل الحي (ZIP)" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="sr-only" />
        <span className="inline-flex h-9 items-center rounded-lg border border-line-strong bg-surface px-3.5 text-sm text-cream">{file ? 'غيّر الملف' : 'اختار الملف'}</span>
        <span dir={file ? 'ltr' : undefined} className="min-w-0 truncate text-sm text-muted">
          {file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} ميجا` : `لحد ${MAX_MB} ميجا`}
        </span>
      </label>
      {tooBig && <p className="mt-1.5 text-[13px] text-late-text">الملف أكبر من {MAX_MB} ميجا.</p>}
      <details className="mt-3 rounded-xl border border-line px-3 py-2 text-[12.5px] leading-6 text-muted">
        <summary className="cursor-pointer text-soft">الـ ZIP فيه إيه؟</summary>
        <p className="mt-1">
          زي ما برنامج الـ 3D بيطلّعه: <span dir="ltr">data.json</span> (العماير ومكان كل وحدة على الواجهة والشجر)، و<span dir="ltr">site.glb</span> و
          <span dir="ltr">buildings.glb</span> و<span dir="ltr">sky_2k.jpg</span>، وفولدر <span dir="ltr">veg/</span> (الشجر والعربيات والنجيلة) وفولدر{' '}
          <span dir="ltr">tex/</span> (الخامات).
        </p>
        <p className="mt-1">حالة كل وحدة وسعرها مش في الملف: الموقع بياخدهم من السيستم على طول.</p>
      </details>

      {error && <Alert className="mt-4">{error}</Alert>}
      {done && <p className="mt-4 rounded-xl bg-ok/10 px-3 py-2 text-[13px] text-ok-text">{done}</p>}

      <div className="mt-5 flex flex-wrap gap-3">
        <Button fit loading={busy && !!file} disabled={!file || tooBig || busy} onClick={() => void upload()}>
          {row ? 'بدّل الموديل الحي' : 'ارفع الموديل الحي'}
        </Button>
        {row && !sure && (
          <Button fit variant="secondary" disabled={busy} onClick={() => setSure(true)}>
            شيل الموديل الحي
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
