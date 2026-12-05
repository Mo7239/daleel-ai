// "وحدة جديدة": one complete form — the project (only projects that take listings), the building and the code, the facts, its place on the map (its project's pin unless it has its own, batch T1), its 3D tour (batch T3), 3 to 6 photos, the video and its first
// price with its validity. There are no drafts: "ضيف الوحدة" stays off, with the list of what is missing, until
// everything is there. The unit stays off the site until its price goes live: a staff member's goes to the admins;
// an admin sees the whole unit once more ("راجع قبل ما تنزّل") and publishes it with "أكّد ونزّل".
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { Alert } from '@/components/ui/Alert'
import { Button } from '@/components/ui/Button'
import { Icon } from '@/components/ui/Icon'
import { pinIn } from '@/lib/api/places'
import { isApiError, placesApi, projectsApi, toursApi, unitsDeskApi, type DeskPhoto, type DeskUnitFacts, type DeskVideo, type LayoutRow, type NewUnit, type TourChoice, type UnitChoices } from '@/lib/api'

import { Modal } from '../Modal'
import { ProjectPicker } from '../projects/ProjectPicker'
import { useProjectParam, withProject } from '../projects/projectParam'
import { ValidityField } from '../prices/ValidityField'
import { cairo } from '../reminders/time'
import { useStaffSession } from '../useStaffSession'
import { blockWord, cleanFacts, dateLabel, EMPTY_FACTS, forMarket, minPrice, missingFacts, MIN_PHOTOS, priceLabel } from './facts'
import { FactsFields } from './FactsFields'
import { MediaEditor } from './MediaEditor'
import { TourFields } from './TourFields'
import { UnitPlaceFields, type PlaceValue } from './UnitPlaceFields'

const digits = (s: string) => Number(s.replace(/[^\d]/g, ''))

export function NewUnitPage() {
  const { auth, me } = useStaffSession()
  const admin = me?.role === 'admin'
  const api = useMemo(() => unitsDeskApi(auth.client), [auth.client])
  const places = useMemo(() => placesApi(auth.client), [auth.client])
  const [place, setPlace] = useState<PlaceValue>({ same: true, pin: null })
  const tours = useMemo(() => toursApi(auth.client), [auth.client])
  const [tour, setTour] = useState<TourChoice>({ mode: 'auto' })
  const [layouts, setLayouts] = useState<{ project: string; rows: LayoutRow[] } | null>(null)
  const navigate = useNavigate()
  const [project, setProject] = useProjectParam()
  const today = cairo().day
  // the form's choices, for the project they were loaded for (a stale project's are never shown)
  const [loaded, setLoaded] = useState<{ project: string | null; choices: UnitChoices } | null>(null)
  const choices = loaded && loaded.project === project ? loaded.choices : null
  const market = choices?.market ?? 'sale'
  const setChoices = (c: UnitChoices) => setLoaded({ project, choices: c })
  const [building, setBuilding] = useState('')
  const [code, setCode] = useState('')
  const [facts, setFacts] = useState<DeskUnitFacts>(EMPTY_FACTS)
  const [photos, setPhotos] = useState<DeskPhoto[]>([])
  const [video, setVideo] = useState<DeskVideo | null>(null)
  const [price, setPrice] = useState('')
  const [until, setUntil] = useState<string | null>(null)
  const [uploading, setUploading] = useState(false)
  const [reviewing, setReviewing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [adding, setAdding] = useState<string | null>(null) // the new building's code while typing it
  const [addError, setAddError] = useState<string | null>(null)

  useEffect(() => {
    let live = true
    api
      .choices(project)
      .then((c) => {
        if (!live) return
        setLoaded({ project, choices: c })
        // each market's own part of the form: a flat for rent's terms, a plot's facts (batch L1)
        setFacts((f) => forMarket(f, c.market))
      })
      .catch((e: unknown) => live && setError(isApiError(e) ? e.message : 'مقدرناش نجيب البيانات.'))
    return () => {
      live = false
    }
  }, [api, project])
  const formProject = choices?.project ?? null
  useEffect(() => {
    // the project's layouts, for the 3D tour (batch T3); none: the form simply offers no choice of layout
    if (!formProject) return
    const ctrl = new AbortController()
    tours
      .layouts(formProject, ctrl.signal)
      .then((rows) => setLayouts({ project: formProject, rows }))
      .catch(() => {})
    return () => ctrl.abort()
  }, [tours, formProject])
  const projectLayouts = layouts && layouts.project === formProject ? layouts.rows : []
  const pickProject = (code: string | null) => {
    setTour({ mode: 'auto' })
    setBuilding('')
    setCode('')
    setAdding(null)
    setError(null)
    setProject(code)
  }

  const addBuilding = async () => {
    if (!choices || !adding?.trim()) return
    setAddError(null)
    try {
      const made = await projectsApi(auth.client).addBuilding(choices.project, adding.trim().toUpperCase())
      const fresh = await api.choices(choices.project)
      setChoices(fresh)
      setBuilding(made.id)
      setCode(fresh.buildings.find((x) => x.id === made.id)?.next_code ?? '')
      setAdding(null)
    } catch (e) {
      setAddError(isApiError(e) ? e.message : `مقدرناش نضيف ${blockWord(market)}.`)
    }
  }

  // a plot's form takes a price per m²: its total is what the API keeps (and the admin approves)
  const total = market === 'land' ? Math.round(digits(price) * Number(facts.area_m2 || 0)) : digits(price)
  const missing = [
    ...(!building ? [blockWord(market)] : []),
    ...(!code.trim() ? ['الكود'] : []),
    ...missingFacts(facts, market),
    ...(digits(price) < minPrice(market) ? [priceLabel(market)] : []),
    ...(until === '' ? ['ميعاد نهاية السعر'] : []),
    ...(photos.length < MIN_PHOTOS ? [`${MIN_PHOTOS} صور على الأقل`] : []),
    ...(!video ? ['الفيديو'] : []),
    ...(!place.same && !place.pin ? ['مكان الوحدة على الخريطة'] : []),
  ]
  const body = (): NewUnit | null =>
    video
      ? { ...cleanFacts(facts), building_id: building, code: code.trim().toUpperCase(), photo_keys: photos.map((p) => p.key), video_key: video.key, price_egp: total, price_until: until || null, confirmed: admin, place: place.same || !place.pin ? null : { same_as_project: false, pin: pinIn(place.pin) }, tour: market === 'land' || tour.mode === 'auto' ? null : tour }
      : null
  const save = async () => {
    const b = body()
    if (missing.length || !b) return
    setBusy(true)
    setError(null)
    try {
      const unit = await api.create(b)
      navigate(`/units/${unit.code}`, { replace: true, state: { created: unit.listed ? 'live' : 'waiting' } })
    } catch (e) {
      setReviewing(false)
      setError(isApiError(e) ? e.message : 'مقدرناش نضيف الوحدة. جرّب تاني.')
    } finally {
      setBusy(false)
    }
  }
  const b = choices?.buildings.find((x) => x.id === building)
  const label = (list: { value: string; label: string }[] | undefined, v: string) => list?.find((x) => x.value === v)?.label ?? v

  return (
    <div className="mx-auto max-w-[1300px]">
      <Link to={`/units${withProject(project)}`} className="inline-flex items-center gap-1 text-sm text-muted hover:text-cream">
        <Icon name="chevronStart" size={15} />
        الوحدات
      </Link>
      <h1 className="mt-3 font-kufi text-[28px] font-bold">{market === 'land' ? 'قطعة أرض جديدة' : 'وحدة جديدة'}</h1>
      <p className="mt-1.5 text-sm text-muted">
        لازم كل البيانات والصور والفيديو والسعر يبقوا جاهزين. {admin ? 'بعد ما تراجعها وتأكد، بتنزل على الموقع ولدليل على طول.' : 'الوحدة بتفضل مخفية لحد ما أدمن يوافق على سعرها.'}
      </p>
      <ProjectPicker value={project} onChange={pickProject} mode="listing" className="mt-5" />
      {error && <Alert className="mt-4">{error}</Alert>}
      {!choices && !error && <p className="py-10 text-center text-muted">بنجهز الفورم…</p>}
      {choices && (
        <div className="mt-6 grid gap-5 lg:grid-cols-[minmax(0,1fr)_400px]">
          <section aria-label="الصور والفيديو" className="rounded-2xl border border-line bg-card p-5">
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
            <div className="mt-6 border-t border-line pt-5">
              <h2 className="font-semibold">مكان الوحدة</h2>
              <div className="mt-3">
                <UnitPlaceFields value={place} projectPin={choices.project_pin ?? null} onChange={setPlace} resolve={places.resolve} />
              </div>
            </div>
            {market !== 'land' && (
              <div className="mt-6 border-t border-line pt-5">
                <TourFields
                  project={choices.project}
                  layouts={projectLayouts}
                  type={facts.unit_type_code}
                  bathrooms={facts.bathrooms ?? choices.types.find((t) => t.value === facts.unit_type_code)?.bathrooms ?? null}
                  finishing={facts.finishing}
                  value={tour}
                  onChange={setTour}
                />
              </div>
            )}
          </section>
          <aside className="flex flex-col gap-4">
            <section aria-label="بيانات الوحدة" className="rounded-2xl border border-line bg-card p-5">
              <h2 className="font-semibold">{market === 'land' ? 'بيانات القطعة' : 'بيانات الوحدة'}</h2>
              <div className="mt-4 grid grid-cols-2 gap-3">
                <div className="relative text-[12.5px] text-muted">
                  {adding === null && (
                    <button type="button" onClick={() => (setAdding(''), setAddError(null))} className="absolute end-0 top-0 text-[12px] text-bronze hover:underline">
                      {market === 'land' ? 'بلوك جديد' : 'عمارة جديدة'}
                    </button>
                  )}
                  <label htmlFor="unit-building">{blockWord(market)}</label>
                  <select
                    id="unit-building"
                    value={building}
                    onChange={(e) => {
                      setBuilding(e.target.value)
                      setCode(choices.buildings.find((x) => x.id === e.target.value)?.next_code ?? '')
                    }}
                    className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm text-cream outline-none"
                  >
                    <option value="" disabled>
                      اختار
                    </option>
                    {choices.buildings.map((x) => (
                      <option key={x.id} value={x.id}>
                        {x.code} · {x.phase_ar}
                      </option>
                    ))}
                  </select>
                </div>
                <label htmlFor="unit-code" className="text-[12.5px] text-muted">
                  الكود <span className="text-faint">· مبيتغيرش بعدين</span>
                  <input id="unit-code" dir="ltr" value={code} maxLength={10} onChange={(e) => setCode(e.target.value.toUpperCase())} placeholder="A-201" className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm uppercase outline-none focus:border-bronze/60" />
                </label>
              </div>
              {adding !== null && (
                <div className="mt-3 rounded-xl border border-line bg-ink/30 p-3">
                  <label htmlFor="new-building" className="text-[12.5px] text-muted">
                    {market === 'land' ? 'كود البلوك الجديد' : 'كود العمارة الجديدة'} <span className="text-faint">· زي {market === 'land' ? 'B12' : 'B أو C2'}</span>
                    <input id="new-building" dir="ltr" value={adding} maxLength={5} onChange={(e) => setAdding(e.target.value.toUpperCase())} className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-sm uppercase outline-none focus:border-bronze/60" />
                  </label>
                  {addError && <p className="mt-2 text-[12.5px] text-late-text">{addError}</p>}
                  <div className="mt-2.5 flex gap-2">
                    <Button fit variant="secondary" disabled={!adding.trim()} onClick={() => void addBuilding()}>
                      {market === 'land' ? 'ضيف البلوك' : 'ضيف العمارة'}
                    </Button>
                    <button type="button" onClick={() => setAdding(null)} className="px-3 text-sm text-muted hover:text-cream">
                      إلغاء
                    </button>
                  </div>
                </div>
              )}
              <div className="mt-3">
                <FactsFields facts={facts} choices={choices} onChange={setFacts} />
              </div>
            </section>
            <section aria-label="السعر" className="rounded-2xl border border-line bg-card p-5">
              <h2 className="font-semibold">{priceLabel(market)}</h2>
              <label htmlFor="unit-price" className="mt-3 block text-[12.5px] text-muted">
                {market === 'rent' ? 'الإيجار بالجنيه في الشهر' : market === 'land' ? 'سعر المتر بالجنيه' : 'السعر بالجنيه'}
                <input id="unit-price" dir="ltr" inputMode="numeric" value={price} onChange={(e) => setPrice(e.target.value.replace(/[^\d,]/g, ''))} placeholder={market === 'rent' ? '8,500' : market === 'land' ? '9,000' : '6,500,000'} className="mt-1.5 h-10 w-full rounded-xl border border-line-strong bg-ink/40 px-3 text-end text-sm outline-none focus:border-bronze/60" />
              </label>
              {market === 'land' && total > 0 && (
                <p className="mt-2 text-[13px] text-muted" aria-live="polite">
                  سعر القطعة كلها: <b className="text-soft">{total.toLocaleString('en-US')} جنيه</b>
                </p>
              )}
              <div className="mt-3">
                <ValidityField until={until} min={today} onChange={setUntil} idPrefix="unit-price" />
              </div>
            </section>
            <section className="rounded-2xl border border-line bg-card p-5">
              {missing.length > 0 ? (
                <p className="text-sm text-muted">
                  <span className="text-soft">ناقص:</span> {missing.join('، ')}
                </p>
              ) : (
                <p className="text-sm text-ok">كله جاهز.</p>
              )}
              <Button className="mt-4" loading={busy && !reviewing} disabled={missing.length > 0 || uploading} onClick={() => (admin ? setReviewing(true) : void save())}>
                {admin ? 'راجع قبل ما تنزّل' : 'ضيف الوحدة وابعت سعرها للأدمن'}
              </Button>
            </section>
          </aside>
        </div>
      )}

      {reviewing && choices && (
        <Modal title="راجع قبل ما تنزّل" busy={busy} wide onClose={() => setReviewing(false)}>
          <p className="mt-2 text-sm text-muted">دي الوحدة زي ما هتنزل على الموقع ولدليل أول ما تأكد.</p>
          <div className="mt-4 grid grid-cols-3 gap-2">
            {photos.map((p, i) => (
              <img key={p.key} src={p.card} alt={`صورة ${i + 1}`} className="aspect-[4/3] w-full rounded-lg object-cover" />
            ))}
          </div>
          <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2.5 text-sm sm:grid-cols-3">
            {[
              ['المشروع', choices.project_ar],
              ['الكود', code.trim().toUpperCase()],
              [blockWord(market), b ? `${b.code} · ${b.phase_ar}` : ''],
              ...(facts.land
                ? [
                    ['المساحة', `${Number(facts.area_m2)} م²`],
                    ['الاستخدام', label(choices.land_uses, facts.land.land_use)],
                    ['نسبة البناء', `${facts.land.build_ratio_pct}%`],
                    ['الارتفاع', `أرضي + ${facts.land.floors_above_ground}`],
                    ['الواجهة', `${Number(facts.land.frontage_m)} م · ${facts.land.facades === 1 ? 'واجهة واحدة' : facts.land.facades === 2 ? 'ناصية' : `${facts.land.facades} واجهات`}`],
                    ['عرض الشارع', `${Number(facts.land.street_width_m)} م`],
                    ['المرافق', label(choices.utilities, facts.land.utilities)],
                    ['الورق', label(choices.papers, facts.land.papers)],
                  ]
                : [
                    ['النوع', label(choices.types, facts.unit_type_code)],
                    ['الحمامات', String(facts.bathrooms ?? '')],
                    ['الدور', facts.floor === 0 ? 'الأرضي' : String(facts.floor)],
                    ['المساحة', `${Number(facts.area_m2)} م²`],
                    ['الجاردن', Number(facts.garden_m2) ? `${Number(facts.garden_m2)} م²` : 'مفيش'],
                    ['الفيو', label(choices.views, facts.view)],
                    ['التشطيب', label(choices.finishings, facts.finishing)],
                  ]),
              [dateLabel(market), facts.delivery_date],
              ...(facts.rent
                ? [
                    ['التأمين', `${(facts.rent.deposit_egp ?? 0).toLocaleString('en-US')} جنيه`],
                    ['أقل مدة', `${facts.rent.min_months} شهر`],
                    ['الفرش', label(choices.furnishings, facts.rent.furnishing)],
                  ]
                : []),
              ['الصور', `${photos.length} (أول واحدة الغلاف)`],
              ['الفيديو', video ? 'موجود' : '—'],
              [priceLabel(market), `${digits(price).toLocaleString('en-US')} جنيه${market === 'rent' ? ' في الشهر' : ''}`],
              ...(market === 'land' ? [['السعر الكلي', `${total.toLocaleString('en-US')} جنيه`]] : []),
              ['الصلاحية', until ? `لحد ${until}` : 'مفتوحة'],
            ].map(([k, v]) => (
              <div key={k}>
                <dt className="text-[12px] text-faint">{k}</dt>
                <dd className={k === 'السعر' ? 'font-semibold' : ''}>{v}</dd>
              </div>
            ))}
          </dl>
          <div className="mt-5 flex flex-wrap gap-3">
            <Button fit loading={busy} onClick={() => void save()}>
              أكّد ونزّل
            </Button>
            <Button fit variant="secondary" disabled={busy} onClick={() => setReviewing(false)}>
              ارجع عدّل
            </Button>
          </div>
        </Modal>
      )}
    </div>
  )
}
