// One unit for the team: the status (اتحجزت / اتباعت / رجعت متاحة, with what it cancels shown first), the photos and
// the video (saved together, never below 3 photos or without the video), the facts (the code and the building are
// fixed), its place on the map (its project's pin or its own, batch T1), its 3D tour (batch T3), the upcoming viewings
// and "اللي اتغيّر".
import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { isApiError, placesApi, unitsDeskApi, type DeskPhoto, type DeskUnit, type DeskUnitFacts, type DeskUnitStatus, type DeskVideo, type UnitChoices } from '@/lib/api'
import { cx } from '@/lib/cx'

import { Box } from '../requests/bits'
import { useStaffSession } from '../useStaffSession'
import { blockWord, cleanFacts, missingFacts, MIN_PHOTOS, STATUS_TONE, withMonth } from './facts'
import { FactsFields } from './FactsFields'
import { MediaEditor } from './MediaEditor'
import { PlaceSection } from './PlaceSection'
import { TourSection } from './TourSection'
import { StatusDialog } from './StatusDialog'

/** The status buttons: a flat for rent that is taken "اتأجرت" (the same status as "اتباعت" underneath). */
function moves(status: DeskUnitStatus, market: string): { to: DeskUnitStatus; label: string; tone: string }[] {
  const gone = market === 'rent' ? 'اتأجرت' : 'اتباعت'
  const back = { to: 'available' as const, label: 'رجعت متاحة', tone: 'border-ok/40 bg-ok/10 text-ok' }
  if (status === 'available')
    return [
      { to: 'reserved', label: 'اتحجزت', tone: 'border-warn/40 bg-warn/10 text-warn' },
      { to: 'sold', label: gone, tone: 'border-line-strong' },
    ]
  if (status === 'reserved') return [{ to: 'sold', label: gone, tone: 'border-line-strong' }, back]
  return [back]
}
const FAILED = 'مقدرناش نحفظ. جرّب تاني.'

export function UnitPage() {
  const { code = '' } = useParams()
  const location = useLocation()
  const state = location.state as { back?: string; created?: 'live' | 'waiting' } | null
  const { auth } = useStaffSession()
  const api = useMemo(() => unitsDeskApi(auth.client), [auth.client])
  const places = useMemo(() => placesApi(auth.client), [auth.client])
  const [unit, setUnit] = useState<DeskUnit | null>(null)
  const [choices, setChoices] = useState<UnitChoices | null>(null)
  const [facts, setFacts] = useState<DeskUnitFacts | null>(null)
  const [photos, setPhotos] = useState<DeskPhoto[]>([])
  const [video, setVideo] = useState<DeskVideo | null>(null)
  const [uploading, setUploading] = useState(false)
  const [busy, setBusy] = useState<'facts' | 'media' | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(
    state?.created === 'live' ? 'الوحدة اتضافت وظاهرة على الموقع ولدليل.' : state?.created === 'waiting' ? 'الوحدة اتضافت، وسعرها اتبعت للأدمن. هتظهر على الموقع أول ما يوافق.' : null,
  )
  const [moving, setMoving] = useState<DeskUnitStatus | null>(null)

  const show = (u: DeskUnit) => {
    setUnit(u)
    setFacts(u.facts)
    setPhotos(u.photos)
    setVideo(u.video)
  }
  useEffect(() => {
    const ctrl = new AbortController()
    api
      .detail(code, ctrl.signal)
      .then(show)
      .catch((e: unknown) => !ctrl.signal.aborted && setError(isApiError(e) ? e.message : 'مقدرناش نجيب الوحدة.'))
    return () => ctrl.abort()
  }, [api, code])
  const projectCode = unit?.project
  useEffect(() => {
    // its own project's choices (its buildings, and the rental terms' furnishings for a flat for rent)
    if (projectCode) api.choices(projectCode).then(setChoices).catch(() => {})
  }, [api, projectCode])

  const save = async (what: 'facts' | 'media') => {
    if (!unit) return
    setBusy(what)
    setError(null)
    setNotice(null)
    try {
      const u = what === 'facts' && facts ? await api.update(unit.code, cleanFacts(facts)) : await api.setMedia(unit.code, { photo_keys: photos.map((p) => p.key), video_key: video?.key ?? '' })
      show(u)
      setNotice(what === 'facts' ? 'البيانات اتحفظت.' : 'الصور والفيديو اتحفظوا، والموقع اتحدّث.')
    } catch (e) {
      setError(isApiError(e) ? e.message : FAILED)
    } finally {
      setBusy(null)
    }
  }

  const back = (
    <Link to={`/units${state?.back ?? ''}`} className="inline-flex items-center gap-1 text-sm text-muted hover:text-cream">
      <Icon name="chevronStart" size={15} />
      الوحدات
    </Link>
  )
  if (!unit || !facts) {
    return (
      <div className="mx-auto max-w-[1300px]">
        {back}
        <div className="mt-6 rounded-2xl border border-line bg-card p-8 text-center text-muted">{error ? <Alert>{error}</Alert> : 'بنجيب الوحدة…'}</div>
      </div>
    )
  }
  const factsDirty = JSON.stringify(cleanFacts(facts)) !== JSON.stringify(cleanFacts(unit.facts))
  const mediaDirty = photos.map((p) => p.key).join() !== unit.photos.map((p) => p.key).join() || video?.key !== unit.video?.key
  const mediaShort = photos.length < MIN_PHOTOS || !video

  return (
    <div className="mx-auto max-w-[1300px]">
      {back}
      <header className="mt-3 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-line bg-card p-5">
        <div>
          <div className="flex items-center gap-3">
            <h1 className="font-kufi text-[26px] font-bold">
              <bdi dir="ltr">{unit.code}</bdi>
            </h1>
            <span className={cx('rounded-md px-2 py-0.5 text-[13px]', STATUS_TONE[unit.status])}>{unit.status_ar}</span>
            {!unit.listed && (
              <Link to={unit.price_request ? `/prices?tab=requests&code=${unit.price_request}` : '/prices'} className="rounded-md bg-bronze/12 px-2 py-0.5 text-[13px] text-bronze hover:underline">
                مخفية لحد موافقة السعر{unit.price_request && ` (${unit.price_request})`}
              </Link>
            )}
          </div>
          <p className="mt-1.5 text-sm text-muted">
            {unit.type_ar} · {unit.market === 'land' ? 'بلوك' : 'عمارة'} {unit.building} · {unit.phase_ar} · {unit.favorites} حفظوها · {unit.market === 'rent' ? 'الإيجار' : 'السعر'}: {withMonth(unit.price_ar, unit.market)}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {moves(unit.status, unit.market).map((m) => (
            <button key={m.to} type="button" onClick={() => setMoving(m.to)} className={cx('h-10 cursor-pointer rounded-xl border px-4 text-sm hover:brightness-110', m.tone)}>
              {m.label}
            </button>
          ))}
        </div>
      </header>
      {error && <Alert className="mt-4">{error}</Alert>}
      {notice && (
        <div role="status" className="mt-4 rounded-xl border border-ok/35 bg-ok/8 px-4 py-3 text-sm text-soft">
          {notice}
        </div>
      )}

      <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex min-w-0 flex-col gap-5">
        <section aria-label="الصور والفيديو" className="rounded-2xl border border-line bg-card p-5">
          {choices && (
            <MediaEditor
              api={api}
              photos={photos}
              video={video}
              maxPhotos={choices.max_photos}
              maxImageMb={choices.max_image_mb}
              maxVideoMb={choices.max_video_mb}
              onChange={(p, v) => (setPhotos(p), setVideo(v))}
              onBusy={setUploading}
            />
          )}
          {mediaDirty && (
            <div className="mt-4 flex flex-wrap items-center gap-3">
              <Button fit loading={busy === 'media'} disabled={mediaShort || uploading} onClick={() => void save('media')}>
                احفظ الصور والفيديو
              </Button>
              <Button fit variant="secondary" disabled={busy !== null} onClick={() => (setPhotos(unit.photos), setVideo(unit.video))}>
                رجّع زي ما كانت
              </Button>
              {mediaShort && <span className="text-sm text-late-text">لازم {MIN_PHOTOS} صور على الأقل وفيديو.</span>}
            </div>
          )}
        </section>
        <PlaceSection key={unit.code} unit={unit} places={places} onSaved={(msg) => (setError(null), setNotice(msg))} />
        {unit.market !== 'land' && unit.tour && (
          <TourSection key={`tour-${unit.code}`} unit={unit} start={unit.tour} choices={choices} client={auth.client} onSaved={(msg) => (setError(null), setNotice(msg))} />
        )}
        </div>

        <aside className="flex flex-col gap-4">
          <section aria-label="بيانات الوحدة" className="rounded-2xl border border-line bg-card p-5">
            <h2 className="font-semibold">بيانات الوحدة</h2>
            <p className="mt-1 text-[12.5px] text-faint">الكود و{blockWord(unit.market).replace('ال', '')} ثابتين.</p>
            {choices && (
              <div className="mt-4">
                <FactsFields facts={facts} choices={choices} onChange={setFacts} />
              </div>
            )}
            <Button className="mt-4" loading={busy === 'facts'} disabled={!factsDirty || missingFacts(facts, unit.market).length > 0} onClick={() => void save('facts')}>
              احفظ التعديل
            </Button>
          </section>
          <Box title="أسعارها" className="bg-card">
            {unit.prices.length ? (
              <ol className="flex flex-col gap-2 text-[13px]">
                {unit.prices.map((p, i) => (
                  <li key={i} className={cx('flex items-start justify-between gap-2', !p.current && 'text-muted')}>
                    <span>
                      <span className={cx(p.current && 'font-semibold text-cream')}>{p.price_ar}</span>
                      <span className="block text-[11.5px] text-faint">
                        من {p.from_ar} · {p.until_ar === 'مفتوحة' ? 'مفتوحة' : `لحد ${p.until_ar}`}
                        {p.approved_by && ` · وافق ${p.approved_by}`}
                      </span>
                    </span>
                    <span className="text-[11.5px] text-faint">{p.current ? 'دلوقتي' : p.version}</span>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-sm text-muted">لسه مالهاش سعر.</p>
            )}
            <Link to={`/prices?q=${unit.code}`} className="mt-3 inline-block text-[13px] text-bronze hover:underline">
              عدّل السعر من الأسعار
            </Link>
          </Box>
          <Box title={`المعاينات الجاية (${unit.viewings.length})`} className="bg-card">
            {unit.viewings.length ? (
              <ul className="flex flex-col gap-1.5 text-[13px]">
                {unit.viewings.map((v) => (
                  <li key={v.code}>
                    {v.customer_id ? (
                      <Link to={`/customers/${v.customer_id}`} className="hover:text-bronze">
                        {v.customer}
                      </Link>
                    ) : (
                      v.customer
                    )}{' '}
                    <span className="text-muted">· {v.when_ar}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-sm text-muted">مفيش.</p>
            )}
          </Box>
          <Box title="اللي اتغيّر" className="bg-card">
            {unit.history.length ? (
              <ol className="flex flex-col gap-3 text-[13.5px]">
                {unit.history.map((h, i) => (
                  <li key={i}>
                    {h.text}
                    <p className="text-[12px] text-faint">{h.at_ar}</p>
                  </li>
                ))}
              </ol>
            ) : (
              <p className="text-sm text-muted">لسه محدش غيّر حاجة من اللوحة.</p>
            )}
          </Box>
        </aside>
      </div>

      {moving && (
        <StatusDialog
          unit={unit}
          to={moving}
          api={api}
          client={auth.client}
          onClose={() => setMoving(null)}
          onDone={(u, cancelled) => {
            setMoving(null)
            show(u)
            setError(null)
            setNotice(`الوحدة بقت ${u.status_ar}.` + (cancelled ? ` واتلغت ${cancelled === 1 ? 'معاينة عميل تاني' : `${cancelled} معاينات`} واتبعتلهم إيميل.` : ''))
          }}
        />
      )}
    </div>
  )
}
