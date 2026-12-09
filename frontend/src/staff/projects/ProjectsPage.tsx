// "المشاريع" (admins only, batch P1): every project — its market (تمليك / إيجار / أراضي, fixed once it exists), its
// place, whether it takes listings yet (one of its Arabic PDFs live in Daleel's search) and what it holds.
// "مشروع جديد" adds one; "عدّل" changes all but its market and prefix; "امسح" asks for the name and is refused while anything hangs on the project. Each project's
// pin on the map can be set or moved from its row ("المكان", batch T1), and a project for sale takes its 3D model from
// "موديل المشروع (3D)" (batch M1) and its live model from "الموديل الحي (3D)" (batch M3).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, Navigate } from 'react-router'

import { PlacePicker } from '@/components/map/PlacePicker'
import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, MARKET_AR, placesApi, projectsApi, type Market, type Pin, type PlacesApi, type ProjectRow, type ProjectsBoard } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Modal } from '../Modal'
import { useStaffSession } from '../useStaffSession'
import { LiveModelDialog } from './LiveModelDialog'
import { MasterplanDialog } from './MasterplanDialog'
import { ProjectDialog } from './ProjectDialog'

const TABS: ('all' | Market)[] = ['all', 'sale', 'rent', 'land']
const MARKET_TONE: Record<Market, string> = {
  sale: 'border-bronze/45 text-bronze',
  rent: 'border-[#9fc4d8]/45 text-[#9fc4d8]',
  land: 'border-[#b9cf8f]/45 text-[#b9cf8f]',
}
const STATE_TONE: Record<ProjectRow['state'], string> = {
  ready: 'bg-ok/10 text-ok-text',
  waiting: 'bg-warn/10 text-warn-text',
  preparing: 'bg-[#9fc4d8]/10 text-[#9fc4d8]',
  failed: 'bg-late/10 text-late-text',
}

export function ProjectsPage() {
  const { me, auth } = useStaffSession()
  const api = useMemo(() => projectsApi(auth.client), [auth.client])
  const places = useMemo(() => placesApi(auth.client), [auth.client])
  const [pinning, setPinning] = useState<ProjectRow | null>(null)
  const [board, setBoard] = useState<ProjectsBoard | null>(null)
  const [tab, setTab] = useState<'all' | Market>('all')
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [deleting, setDeleting] = useState<ProjectRow | null>(null)
  const [editing, setEditing] = useState<ProjectRow | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [modelling, setModelling] = useState<ProjectRow | null>(null)
  const [living, setLiving] = useState<ProjectRow | null>(null)

  const load = useCallback(
    (signal?: AbortSignal) =>
      api
        .board(signal)
        .then((b) => (setBoard(b), setError(null)))
        .catch((e: unknown) => !signal?.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب المشاريع.')),
    [api],
  )
  useEffect(() => {
    const ctrl = new AbortController()
    void load(ctrl.signal)
    return () => ctrl.abort()
  }, [load])

  if (me && me.role !== 'admin') return <Navigate to="/" replace />
  const rows = board?.rows.filter((r) => tab === 'all' || r.market === tab) ?? []

  return (
    <div className="mx-auto max-w-[1300px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="font-kufi text-[28px] font-bold">المشاريع</h1>
          <p className="mt-1.5 text-sm text-muted">كل مشروع ليه نوع واحد. الإعلانات بتتضاف بس للمشروع اللي ليه مستند عربي جاهز.</p>
        </div>
        <button type="button" onClick={() => setAdding(true)} className="inline-flex h-11 cursor-pointer items-center gap-2 rounded-xl bg-bronze px-5 text-sm font-semibold text-on-bronze hover:brightness-105">
          <Icon name="plus" size={17} />
          مشروع جديد
        </button>
      </div>
      <nav aria-label="نوع المشروع" className="mt-5 flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button key={t} type="button" aria-pressed={t === tab} onClick={() => setTab(t)} className={cx('flex h-10 cursor-pointer items-center gap-2 rounded-xl border px-4 text-sm', t === tab ? 'border-bronze/50 bg-bronze/12 text-bronze' : 'border-line-strong text-soft hover:bg-cream/5')}>
            {t === 'all' ? 'الكل' : MARKET_AR[t]}
            <span className="text-[12px] opacity-70">{board?.counts[t] ?? ''}</span>
          </button>
        ))}
      </nav>
      {notice && <p role="status" className="mt-4 rounded-xl border border-ok/30 bg-ok/8 px-4 py-3 text-sm text-ok-text">{notice}</p>}
      {error && <Alert className="mt-4">{error}</Alert>}
      {!board && !error && <p className="py-10 text-center text-muted">بنجيب المشاريع…</p>}
      {board && rows.length === 0 && <p className="mt-4 rounded-2xl border border-dashed border-line-strong px-5 py-12 text-center text-sm text-muted">مفيش مشاريع هنا.</p>}
      {rows.length > 0 && (
        <div className="mt-4 overflow-x-auto rounded-2xl border border-line bg-card">
          <table className="w-full min-w-[900px] text-sm">
            <thead className="text-[12.5px] text-muted">
              <tr className="border-b border-line">
                {['المشروع', 'النوع', 'المكان', 'الحالة', 'المحتوى', ''].map((h, i) => (
                  <th key={i} className="px-5 py-3 text-start font-medium">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.code} className="border-b border-line/60 last:border-0">
                  <td className="px-5 py-3.5">
                    <b className="block text-[15px] font-semibold">{r.name}</b>
                    <span className="text-[12px] text-faint">
                      {r.developer} · كود الإعلانات <bdi dir="ltr">{r.example_code}</bdi>
                      {r.main && ' (الأساسي)'}
                    </span>
                  </td>
                  <td className="px-5">
                    <span className={cx('rounded-full border px-2.5 py-0.5 text-[12px]', MARKET_TONE[r.market])}>{r.market_ar}</span>
                  </td>
                  <td className="px-5 text-soft">
                    {r.governorate_ar} · {r.city}
                    <span className="block text-[12px] text-faint">{r.area}</span>
                    <button type="button" onClick={() => (setNotice(null), setPinning(r))} className={cx('mt-1 cursor-pointer text-[12px] hover:underline', r.pin ? 'text-bronze' : 'text-warn-text')}>
                      {r.pin ? 'عدّل مكانه على الخريطة' : 'لسه مالوش مكان على الخريطة — حطه'}
                    </button>
                  </td>
                  <td className="px-5">
                    <span className={cx('rounded-full px-2.5 py-0.5 text-[12.5px]', STATE_TONE[r.state])}>{r.state_ar}</span>
                  </td>
                  <td className="px-5 text-[12.5px] leading-5 text-muted">
                    {r.listings ? `${r.listings} إعلان` : 'لسه مفيش إعلانات'}
                    <br />
                    {r.documents ? (
                      <Link to={`/docs?project=${encodeURIComponent(r.code)}`} className="hover:text-bronze">
                        {r.documents === 1 ? 'مستند واحد' : `${r.documents} مستندات`}
                      </Link>
                    ) : (
                      <Link to={`/docs?project=${encodeURIComponent(r.code)}`} className="text-bronze hover:underline">
                        ارفع أول مستند
                      </Link>
                    )}
                    {r.market !== 'land' && (
                      <>
                        <br />
                        <Link to={`/projects/${encodeURIComponent(r.code)}/layouts`} className="hover:text-bronze">
                          نماذج الوحدات (3D)
                        </Link>
                      </>
                    )}
                    {r.market === 'sale' && (
                      <>
                        <br />
                        <button type="button" onClick={() => (setNotice(null), setModelling(r))} className="cursor-pointer hover:text-bronze">
                          موديل المشروع (3D)
                        </button>
                        <br />
                        <button type="button" onClick={() => (setNotice(null), setLiving(r))} className="cursor-pointer hover:text-bronze">
                          الموديل الحي (3D)
                        </button>
                      </>
                    )}
                  </td>
                  <td className="px-5 text-end">
                    <div className="flex justify-end gap-2">
                    <button type="button" onClick={() => (setNotice(null), setEditing(r))} aria-label={`عدّل ${r.name}`} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 text-[13px] text-soft hover:border-bronze/50 hover:text-bronze">
                      عدّل
                    </button>
                    {!r.main && (
                      <button type="button" onClick={() => (setNotice(null), setDeleting(r))} title={r.delete_blocked_ar ?? undefined} className="h-9 cursor-pointer rounded-lg border border-line-strong px-3 text-[13px] text-soft hover:border-late/40 hover:text-late-text">
                        امسح
                      </button>
                    )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {adding && (
        <ProjectDialog
          api={api}
          places={places}
          onClose={() => setAdding(false)}
          onDone={(row) => {
            setAdding(false)
            setNotice(`اتضاف ${row.name}. الخطوة الجاية: ارفع أول مستند عربي ليه من "المستندات".`)
            void load()
          }}
        />
      )}
      {editing && (
        <ProjectDialog
          api={api}
          places={places}
          editing={editing}
          onClose={() => setEditing(null)}
          onDone={(row) => {
            setEditing(null)
            setNotice(`اتحفظ تعديل ${row.name}.`)
            void load()
          }}
        />
      )}
      {pinning && (
        <PlaceDialog
          row={pinning}
          places={places}
          onClose={() => setPinning(null)}
          onDone={() => {
            setPinning(null)
            setNotice(`اتحفظ مكان ${pinning.name}. وحداته هتظهر في المكان ده.`)
            void load()
          }}
        />
      )}
      {modelling && <MasterplanDialog client={auth.client} project={modelling.code} name={modelling.name} onClose={() => setModelling(null)} />}
      {living && <LiveModelDialog client={auth.client} project={living.code} name={living.name} onClose={() => setLiving(null)} />}
      {deleting && (
        <DeleteDialog
          row={deleting}
          onClose={() => setDeleting(null)}
          onDelete={async (confirm) => {
            await api.remove(deleting.code, confirm)
            setDeleting(null)
            setNotice(`اتمسح ${deleting.name}.`)
            void load()
          }}
        />
      )}
    </div>
  )
}

function PlaceDialog({ row, places, onClose, onDone }: { row: ProjectRow; places: PlacesApi; onClose: () => void; onDone: () => void }) {
  const [pin, setPin] = useState<Pin | null>(row.pin ?? null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const changed = pin !== null && (pin.lat !== row.pin?.lat || pin.lng !== row.pin?.lng)
  const save = async () => {
    if (!pin) return
    setBusy(true)
    setError(null)
    try {
      await places.setProject(row.code, pin)
      onDone()
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نحفظ المكان.')
      setBusy(false)
    }
  }
  return (
    <Modal title={`مكان ${row.name}`} busy={busy} wide onClose={onClose}>
      <PlacePicker pin={pin} onChange={setPin} resolve={places.resolve} label={`خريطة: مكان ${row.name}`} className="mt-4" />
      {error && <Alert className="mt-3">{error}</Alert>}
      <div className="mt-4 flex gap-3">
        <Button fit loading={busy} disabled={!changed} onClick={() => void save()}>
          احفظ المكان
        </Button>
        <Button fit variant="secondary" disabled={busy} onClick={onClose}>
          إلغاء
        </Button>
      </div>
    </Modal>
  )
}

function DeleteDialog({ row, onClose, onDelete }: { row: ProjectRow; onClose: () => void; onDelete: (confirm: string) => Promise<void> }) {
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const go = async () => {
    setBusy(true)
    setError(null)
    try {
      await onDelete(typed)
    } catch (e) {
      setError(isApiError(e) ? e.message : 'مقدرناش نمسح المشروع.')
      setBusy(false)
    }
  }
  return (
    <Modal title={`امسح ${row.name}`} busy={busy} onClose={onClose}>
      {row.delete_blocked_ar ? (
        <>
          <p className="mt-3 text-sm leading-7 text-soft">{row.delete_blocked_ar}</p>
          <Button className="mt-5" variant="secondary" onClick={onClose}>
            تمام
          </Button>
        </>
      ) : (
        <>
          <p className="mt-3 text-sm leading-7 text-muted">المسح نهائي. اكتب اسم المشروع بالظبط علشان تأكد:</p>
          <p className="mt-1 font-semibold">{row.name}</p>
          <label className="mt-3 block">
            <span className="sr-only">اسم المشروع</span>
            <input value={typed} onChange={(e) => setTyped(e.target.value)} className="h-11 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm outline-none focus:border-bronze/60" />
          </label>
          {error && <Alert className="mt-3">{error}</Alert>}
          <div className="mt-5 flex gap-3">
            <Button fit loading={busy} disabled={typed.trim() !== row.name} onClick={() => void go()}>
              امسح نهائي
            </Button>
            <Button fit variant="secondary" disabled={busy} onClick={onClose}>
              إلغاء
            </Button>
          </div>
        </>
      )}
    </Modal>
  )
}
