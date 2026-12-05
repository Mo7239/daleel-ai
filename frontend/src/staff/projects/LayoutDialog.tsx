// A unit layout's form (batch T3): a new one — its ZIP, its code, its name and the units it fits (type, bathrooms,
// finishing) — or the name and fit of one already there (`editing`; its file is replaced from the list). The ZIP is
// checked by the API (every room's 360°, the picture sizes); its Arabic reason shows here when it refuses.
import { useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { isApiError, type DeskChoice, type LayoutMeta, type LayoutRow, type ToursApi } from '@/lib/api'

import { Modal } from '../Modal'

const box = 'mt-1.5 h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60'
const lbl = 'block text-[13px] text-soft'

type Props = {
  api: ToursApi
  project: string
  types: DeskChoice[]
  finishings: DeskChoice[]
  maxMb: number
  editing?: LayoutRow
  /** A new layout made for one unit: its type, bathrooms and finishing to start from. */
  start?: Partial<LayoutMeta>
  onClose: () => void
  onDone: (row: LayoutRow) => void
}

export function LayoutDialog({ api, project, types, finishings, maxMb, editing, start, onClose, onDone }: Props) {
  const [file, setFile] = useState<File | null>(null)
  const [code, setCode] = useState(editing?.code ?? start?.code ?? '')
  const [name, setName] = useState(editing?.name ?? '')
  const [type, setType] = useState(editing?.unit_type_code ?? start?.unit_type_code ?? '')
  const [baths, setBaths] = useState(String(editing?.bathrooms ?? start?.bathrooms ?? ''))
  const [finishing, setFinishing] = useState(editing?.finishing ?? start?.finishing ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const flats = types.filter((t) => t.value !== 'land_plot')
  const tooBig = file !== null && file.size > maxMb * 1024 * 1024

  const missing = [
    ...(!editing && !file ? ['ملف ZIP'] : []),
    ...(!editing && !/^[A-Z0-9]{1,10}$/.test(code) ? ['كود النموذج'] : []),
    ...(editing && name.trim().length < 2 ? ['الاسم'] : []),
    ...(!type ? ['النوع'] : []),
    ...(!(Number(baths) >= 1 && Number(baths) <= 10) ? ['عدد الحمامات'] : []),
    ...(!finishing ? ['التشطيب'] : []),
  ]

  const save = async () => {
    if (missing.length || tooBig) return
    setBusy(true)
    setError(null)
    try {
      const fit = { unit_type_code: type, bathrooms: Number(baths), finishing }
      onDone(editing ? await api.edit(project, editing.code, { name: name.trim(), ...fit }) : await api.upload(project, file as File, { code, name: name.trim() || null, ...fit }))
    } catch (e) {
      setError(isApiError(e) ? e.message : editing ? 'مقدرناش نحفظ التعديل.' : 'مقدرناش نرفع النموذج. جرّب تاني.')
      setBusy(false)
    }
  }

  return (
    <Modal title={editing ? `عدّل النموذج ${editing.code}` : 'نموذج جديد'} busy={busy} wide onClose={onClose}>
      {!editing && (
        <>
          <p className={`${lbl} mt-4`}>ملف النموذج (ZIP)</p>
          <label className="mt-1.5 flex cursor-pointer items-center gap-3 rounded-xl border border-dashed border-bronze/45 px-3 py-2.5 hover:bg-bronze/5 has-focus-visible:ring-2 has-focus-visible:ring-bronze-line">
            <input type="file" accept=".zip,application/zip" aria-label="ملف النموذج (ZIP)" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="sr-only" />
            <span className="inline-flex h-9 items-center rounded-lg border border-line-strong bg-surface px-3.5 text-sm text-cream">{file ? 'غيّر الملف' : 'اختار الملف'}</span>
            <span dir={file ? 'ltr' : undefined} className="min-w-0 truncate text-sm text-muted">
              {file ? `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} ميجا` : `لحد ${maxMb} ميجا`}
            </span>
          </label>
          {tooBig && <p className="mt-1.5 text-[13px] text-late-text">الملف أكبر من {maxMb} ميجا.</p>}
          <ZipHelp className="mt-3" />
        </>
      )}
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <label className={lbl}>
          كود النموذج
          <input value={code} dir="ltr" maxLength={10} disabled={Boolean(editing)} onChange={(e) => setCode(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ''))} placeholder="A3" className={`${box} uppercase disabled:opacity-60`} />
        </label>
        <label className={lbl}>
          الاسم {!editing && <span className="text-faint">· اختياري، من الملف لو سبته فاضي</span>}
          <input value={name} maxLength={80} onChange={(e) => setName(e.target.value)} placeholder="شقة 3 أوض" className={box} />
        </label>
      </div>
      <fieldset className="mt-4">
        <legend className={lbl}>الوحدات اللي بياخدها لوحده</legend>
        <p className="mt-1 text-[12px] text-faint">أي وحدة في المشروع بنفس النوع وعدد الحمامات والتشطيب بتعرض النموذج ده من غير ما حد يختاره.</p>
        <div className="mt-2 grid gap-3 sm:grid-cols-3">
          <label className={lbl}>
            النوع
            <select value={type} onChange={(e) => setType(e.target.value)} className={box}>
              <option value="" disabled>
                اختار
              </option>
              {flats.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <label className={lbl}>
            عدد الحمامات
            <input value={baths} dir="ltr" inputMode="numeric" maxLength={2} onChange={(e) => setBaths(e.target.value.replace(/[^\d]/g, ''))} className={box} />
          </label>
          <label className={lbl}>
            التشطيب
            <select value={finishing} onChange={(e) => setFinishing(e.target.value)} className={box}>
              <option value="" disabled>
                اختار
              </option>
              {finishings.map((f) => (
                <option key={f.value} value={f.value}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      </fieldset>
      {busy && !editing && <p className="mt-3 text-[13px] text-muted">بيترفع ويتراجع… الملف الكبير ممكن ياخد دقيقة.</p>}
      {error && <Alert className="mt-3">{error}</Alert>}
      {missing.length > 0 && <p className="mt-3 text-[13px] text-muted">ناقص: {missing.join('، ')}</p>}
      <div className="mt-4 flex gap-3">
        <Button fit loading={busy} disabled={missing.length > 0 || tooBig} onClick={() => void save()}>
          {editing ? 'احفظ التعديل' : 'ارفع النموذج'}
        </Button>
        <Button fit variant="secondary" disabled={busy} onClick={onClose}>
          إلغاء
        </Button>
      </div>
    </Modal>
  )
}

/** What goes in the ZIP, in one look. */
export function ZipHelp({ className }: { className?: string }) {
  return (
    <details className={`rounded-xl border border-line bg-ink/30 px-4 py-3 text-[13px] leading-6 text-soft ${className ?? ''}`}>
      <summary className="cursor-pointer text-cream">إيه اللي جوه ملف الـ ZIP؟</summary>
      <ul className="mt-2 list-disc ps-5">
        <li>
          ملف <bdi dir="ltr">layout.json</bdi>: الأوض والحيطان والأبواب والشبابيك ومكان الكاميرا في كل أوضة.
        </li>
        <li>
          صورة 360 لكل أوضة جوه الشقة باسم الأوضة، زي <bdi dir="ltr">reception.jpg</bdi> و <bdi dir="ltr">kitchen.jpg</bdi> (أو png أو webp).
        </li>
        <li>الصورة عرضها ضعف طولها بالظبط، وعرضها من 2048 لـ 8192 بيكسل.</li>
        <li>البلكونات والتراسات مش محتاجة صور: بتظهر على المسقط بس.</li>
      </ul>
    </details>
  )
}
