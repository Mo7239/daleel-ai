// "ارفع مستند": a new version of a document (picked from the list, never typed) or a new document (title + kind),
// then the PDF — checked before anything is saved (text that can be read, Arabic, not an older version's file) with
// its first words shown — then the version number and dates, and the admin's "راجعت الملف". A searchable document
// is prepared in the background after this; the old version stays live meanwhile.
import { useMemo, useState } from 'react'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { docsApi, isApiError, KIND_AR, type DocInspection, type DocKind, type DocRow } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'
import { useProjectParam } from '../projects/projectParam'
import { useStaffSession } from '../useStaffSession'
import { nextLabel, pagesAr } from './helpers'

const INPUT = 'mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none focus:border-bronze/60'

type Props = { docs: DocRow[]; preset?: string; onClose: () => void; onDone: (code: string) => void }

export function UploadDialog({ docs, preset, onClose, onDone }: Props) {
  const { auth } = useStaffSession()
  const [project] = useProjectParam()                     // the project picked on the page (batch P1)
  const api = useMemo(() => docsApi(auth.client, project), [auth.client, project])
  const [mode, setMode] = useState<'version' | 'new'>(preset || docs.length ? 'version' : 'new')
  const [code, setCode] = useState(preset ?? docs[0]?.code ?? '')
  const [title, setTitle] = useState('')
  const [kind, setKind] = useState<DocKind>('searchable')
  const [file, setFile] = useState<DocInspection | null>(null)
  const [checking, setChecking] = useState(false)
  const target = docs.find((d) => d.code === code)
  const [label, setLabel] = useState(nextLabel(target?.live?.label))
  const [issue, setIssue] = useState('')
  const [until, setUntil] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const searchable = mode === 'version' ? target?.kind === 'searchable' : kind === 'searchable'
  const blocked = file ? (file.duplicate_ar ?? (searchable && !file.has_text ? 'الملف ده صور بس من غير نص يتقري، ودليل مش هيقدر يقراه (الـ OCR لسه مش متاح).' : searchable && !file.arabic ? 'الملفات اللي دليل بيرد منها لازم تكون بالعربي.' : null)) : null
  const ready = !!file && !blocked && label.trim() !== '' && confirmed && (mode === 'version' ? !!target : title.trim().length >= 3) && !(issue && until && until < issue)

  const pick = async (f: File | undefined) => {
    if (!f) return
    setChecking(true)
    setError(null)
    setFile(null)
    try {
      setFile(await api.inspect(f))
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نقرا الملف. جرّب تاني.')
    } finally {
      setChecking(false)
    }
  }
  const choose = (c: string) => {
    setCode(c)
    setLabel(nextLabel(docs.find((d) => d.code === c)?.live?.label))
  }
  const submit = async () => {
    if (!file || !ready) return
    setBusy(true)
    setError(null)
    try {
      const out = await api.upload({
        upload_id: file.upload_id,
        file_name: file.file_name,
        ...(mode === 'version' ? { code } : { title: title.trim(), kind }),
        label: label.trim(),
        issue_date: issue || null,
        valid_until: until || null,
        confirmed: true,
      })
      onDone(out.code)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نرفع الملف. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="ارفع مستند" busy={busy} onClose={onClose}>
      <div className="mt-4 flex flex-col gap-4">
        {!preset && (
          <div role="group" aria-label="نوع الرفع" className="grid grid-cols-2 gap-2 text-sm">
            {(
              [
                ['version', 'نسخة جديدة لمستند موجود'],
                ['new', 'مستند جديد'],
              ] as const
            ).map(([m, t]) => (
              <button key={m} type="button" aria-pressed={mode === m} disabled={m === 'version' && docs.length === 0} onClick={() => (setMode(m), setLabel(m === 'new' ? '1.0' : nextLabel(target?.live?.label)))} className={cx('h-10 cursor-pointer rounded-lg border disabled:cursor-not-allowed disabled:opacity-50', mode === m ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
                {t}
              </button>
            ))}
          </div>
        )}
        {mode === 'version' ? (
          <label className="text-[12.5px] text-muted">
            المستند
            <select value={code} disabled={!!preset} onChange={(e) => choose(e.target.value)} className={INPUT}>
              {docs.map((d) => (
                <option key={d.code} value={d.code}>
                  {d.code} · {d.title}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <>
            <label className="text-[12.5px] text-muted">
              عنوان المستند
              <input value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} placeholder="مثلاً: دليل الصيانة بعد التسليم" className={INPUT} />
            </label>
            <div role="group" aria-label="نوعه" className="flex flex-col gap-2 text-sm">
              {(['searchable', 'reference', 'internal'] as const).map((k) => (
                <button key={k} type="button" aria-pressed={kind === k} onClick={() => setKind(k)} className={cx('flex cursor-pointer items-center justify-between rounded-xl border px-3 py-2.5 text-start', kind === k ? 'border-bronze/50 bg-bronze/8' : 'border-line-strong hover:bg-cream/5')}>
                  <span>{KIND_AR[k]}</span>
                  <span className="text-[12px] text-muted">{k === 'searchable' ? 'العملاء بيسألوا منه' : k === 'reference' ? 'ورق مرجعي، مش بيدخل البحث' : 'للفريق بس'}</span>
                </button>
              ))}
            </div>
          </>
        )}

        <div className="rounded-xl border border-line bg-cream/4 p-4 text-sm">
          {!file && (
            <label className="flex cursor-pointer flex-col items-center gap-1.5 rounded-lg border border-dashed border-line-strong px-4 py-6 text-center text-soft hover:border-bronze/50">
              {checking ? 'بنقرا الملف...' : 'اختار ملف PDF'}
              <span className="text-[12px] text-faint">لحد 25 ميجا</span>
              <input type="file" accept="application/pdf,.pdf" aria-label="ملف PDF" disabled={checking} onChange={(e) => void pick(e.target.files?.[0])} className="sr-only" />
            </label>
          )}
          {file && (
            <>
              <div className="flex items-center justify-between gap-3">
                <b dir="ltr" className="truncate">
                  {file.file_name}
                </b>
                <button type="button" onClick={() => (setFile(null), setConfirmed(false))} className="cursor-pointer text-[12.5px] text-bronze">
                  غيّر الملف
                </button>
              </div>
              <p className="mt-1 text-[12.5px] text-muted">
                {pagesAr(file.pages)} · {file.size_kb >= 1024 ? `${(file.size_kb / 1024).toFixed(1)} ميجا` : `${file.size_kb} كيلو`}
              </p>
              <ul className="mt-3 flex flex-col gap-1.5 text-[13px]">
                <Check ok={file.has_text}>النص بيتقري (مش صور)</Check>
                <Check ok={file.arabic}>عربي</Check>
                <Check ok={!file.duplicate_ar}>مش نفس ملف نسخة قديمة</Check>
              </ul>
              {file.snippet && <p className="mt-3 rounded-lg bg-ink/40 p-3 text-[12.5px] leading-6 text-soft">أول الملف: "{file.snippet}..."</p>}
            </>
          )}
        </div>
        {blocked && <Alert>{blocked}</Alert>}

        <div className="grid grid-cols-3 gap-3 text-[12.5px] text-muted">
          <label>
            رقم النسخة
            <input value={label} maxLength={30} dir="ltr" onChange={(e) => setLabel(e.target.value)} className={INPUT} />
          </label>
          <label>
            تاريخ الإصدار
            <input type="date" value={issue} onChange={(e) => setIssue(e.target.value)} className={INPUT} />
          </label>
          <label>
            صالح لحد <span className="text-faint">(فاضي = مفتوح)</span>
            <input type="date" value={until} min={issue || undefined} onChange={(e) => setUntil(e.target.value)} className={INPUT} />
          </label>
        </div>
        <label className="flex cursor-pointer items-start gap-2 text-[13px] text-soft">
          <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-1 accent-bronze" />
          {searchable ? 'راجعت الملف، ودي المعلومات اللي دليل هيقولها للعملاء من دلوقتي' : 'راجعت الملف وده الورق الصح'}
        </label>
        {error && <Alert>{error}</Alert>}
        <Button loading={busy} disabled={!ready} onClick={() => void submit()}>
          {searchable ? 'نزّلها لدليل' : 'احفظ الملف'}
        </Button>
        <p className="text-[12px] text-faint">
          {searchable
            ? target?.live && mode === 'version'
              ? `نسخة ${target.live.label} هتفضل شغالة لحد ما الجديدة تخلص. لو فشلت، ${target.live.label} مش هتتأثر.`
              : 'دليل هيبدأ يرد منه أول ما يخلص تجهيز.'
            : 'الملف بيتحفظ كورق مرجعي بس، ودليل مش بيقرا منه.'}
        </p>
      </div>
    </Modal>
  )
}

function Check({ ok, children }: { ok: boolean; children: string }) {
  return <li className={ok ? 'text-ok' : 'text-late-text'}>{`${ok ? '✓' : '✗'} ${children}`}</li>
}
